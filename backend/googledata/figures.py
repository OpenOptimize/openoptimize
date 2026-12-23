"""A site's own figures, from every property it uses, with nothing counted twice. Everything
that shows or ranks by Search Console reads it here. See docs/decisions/0071.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit
from uuid import UUID

from django.db.models import Q, QuerySet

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


def _of(
    model: type[PageDay] | type[QueryDay],
    workspace,
    properties: list[Property],
    held: dict[UUID, list[date]] | None = None,
) -> QuerySet:
    """An address's day is taken from the most specific of the properties that holds the
    address and has that day imported. A broader one fills in the days it hasn't. With `held`,
    each property has only those days, whatever is imported meanwhile."""
    properties = sorted(properties, key=lambda p: narrowness(p.site_url), reverse=True)
    counted = Q(pk__in=[])
    for n, prop in enumerate(properties):
        mine = Q(property_id=prop.id)
        if held is not None:
            mine &= Q(day__in=held.get(prop.id, []))
        for narrower in properties[:n]:
            if not _overlap(narrower.site_url, prop.site_url):
                continue
            if held is None:
                days = SearchDay.objects.in_workspace(workspace).filter(property_id=narrower.id).values("day")
            else:
                days = held.get(narrower.id, [])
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
    """The site's figures by page, day and country: what its totals are made of."""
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
