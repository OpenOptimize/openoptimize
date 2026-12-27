"""A site's own figures, from every property it uses, with nothing counted twice. Everything
that shows or ranks by Search Console reads it here. See docs/decisions/0071.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit
from uuid import UUID

from django.db.models import OuterRef, Q, QuerySet, Subquery

from sites.models import SiteScope

from .models import PageDay, Property, QueryDay, SearchDay
from .properties import domain_of, in_use, narrowness, of_site


def _within(scope: SiteScope) -> Q:
    """The addresses a scope covers, as `sites.finding.Rules` decides it."""
    under = scope.path if scope.path.endswith("/") else scope.path + "/"
    return Q(address__host=scope.host) & (
        Q(address__path=scope.path)
        | Q(address__path__startswith=under)
        # A path is kept with its query.
        | Q(address__path__startswith=scope.path + "?")
    )


def in_scopes(scopes: list[SiteScope]) -> Q:
    inside, outside = Q(pk__in=[]), Q(pk__in=[])
    for scope in scopes:
        if scope.kind == SiteScope.Kind.INCLUDE:
            inside |= _within(scope)
        else:
            outside |= _within(scope)
    return inside & ~outside


def _held_by(site_url: str) -> Q:
    """The addresses Google counts in this property."""
    domain = domain_of(site_url)
    if domain is None:
        return Q(address__address__startswith=site_url)
    return Q(address__host=domain) | Q(address__host__endswith="." + domain)


def _overlap(narrower: str, broader: str) -> bool:
    """Whether an address could be in both. Those that can't share one never affect each other,
    and a workspace can use a great many."""
    domain = domain_of(broader)
    if domain is None:
        return narrower.startswith(broader)
    host = domain_of(narrower) or urlsplit(narrower).hostname or ""
    return host == domain or host.endswith("." + domain)


def _giving_way(
    workspace, properties: list[Property], held: dict[UUID, list[date]] | None
) -> dict[UUID, set[date]]:
    """The days of web search a property has only part of (its pages were asked for by country) while a
    broader one has the whole. Those are the broader one's, or pages would stay short for as long as
    the narrower can't be read again. `properties` has the most specific first."""
    broader = {
        p.id: [b for b in properties[n + 1 :] if _overlap(p.site_url, b.site_url)]
        for n, p in enumerate(properties)
    }
    if not any(broader.values()):
        return {}
    days = SearchDay.objects.in_workspace(workspace).filter(property__in=properties)
    rows = PageDay.objects.in_workspace(workspace).filter(property=OuterRef("property"), day=OuterRef("day"))
    # Any one row tells, as a day is replaced whole. With none there is nothing to give way.
    days = days.annotate(country=Subquery(rows.values("country")[:1]))
    part: list = []
    whole: set = set()
    for property_id, day, capped, country in days.values_list("property_id", "day", "capped", "country"):
        if country:
            part.append((property_id, day))
        elif country == "" and not capped:
            whole.add((property_id, day))

    def has(prop: Property, day: date) -> bool:
        return (prop.id, day) in whole and (held is None or day in held.get(prop.id, []))

    found: dict[UUID, set[date]] = {}
    for property_id, day in part:
        if any(has(b, day) for b in broader[property_id]):
            found.setdefault(property_id, set()).add(day)
    return found


def _of(
    model: type[PageDay] | type[QueryDay],
    workspace,
    properties: list[Property],
    held: dict[UUID, list[date]] | None = None,
) -> QuerySet:
    """An address's day is taken from the most specific of the properties that holds the
    address and has that day imported. A broader one fills in the days it hasn't. With `held`,
    each property has only those days, whatever is imported meanwhile. A day held in part gives way
    to a whole one (`_giving_way`)."""
    properties = sorted(properties, key=lambda p: narrowness(p.site_url), reverse=True)
    part = _giving_way(workspace, properties, held)
    counted = Q(pk__in=[])
    for n, prop in enumerate(properties):
        mine = Q(property_id=prop.id) & ~Q(day__in=part.get(prop.id, ()))
        if held is not None:
            mine &= Q(day__in=held.get(prop.id, []))
        for narrower in properties[:n]:
            if not _overlap(narrower.site_url, prop.site_url):
                continue
            gone = part.get(narrower.id, set())
            if held is None:
                days = SearchDay.objects.in_workspace(workspace).filter(property_id=narrower.id)
                days = days.exclude(day__in=gone).values("day")
            else:
                days = [day for day in held.get(narrower.id, []) if day not in gone]
            mine &= ~(_held_by(narrower.site_url) & Q(day__in=days))
        counted |= mine
    # The foreign keys don't hold a figure's address and query to its workspace: this does.
    own = Q(address__workspace=workspace)
    if model is QueryDay:
        own &= Q(query__workspace=workspace)
    return model.objects.in_workspace(workspace).filter(own & counted)


def scopes_of(workspace, site_id) -> Q:
    return in_scopes(list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id)))


def page_days(workspace, site_id) -> QuerySet[PageDay]:
    """The site's figures by page and day: what its totals are made of."""
    return property_days(workspace, site_id).filter(scopes_of(workspace, site_id))


def query_days(workspace, site_id) -> QuerySet[QueryDay]:
    """The same by query. These never add up to `page_days`: Google leaves rare queries out."""
    return _of(QueryDay, workspace, of_site(workspace, site_id)).filter(scopes_of(workspace, site_id))


def property_days(workspace, site_id) -> QuerySet[PageDay]:
    """Everything the site's properties hold, addresses outside its scopes included."""
    return _of(PageDay, workspace, of_site(workspace, site_id))


def workspace_days(
    model: type[PageDay] | type[QueryDay], workspace, held: dict[UUID, list[date]]
) -> QuerySet:
    """The figures of every property the workspace's sites use, from the days `held`. For what
    belongs to a page and not to one site, as a page can be in several."""
    return _of(model, workspace, in_use(workspace), held)
