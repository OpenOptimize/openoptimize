"""A site's own figures, from every property it uses, with nothing counted twice. Everything
that shows or ranks by Search Console reads it here. See docs/decisions/0071 and 0081.

Never add up what two of these functions give, or one of them for two sources: generative AI
is part of the source it is named for, and pages, searches and devices are the same clicks
split in different ways.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit
from uuid import UUID

from django.db.models import Q, QuerySet

from sites.models import SiteScope

from . import kinds
from .models import (
    AppearanceDay,
    PageDay,
    PageDeviceDay,
    Property,
    PropertyDay,
    PropertyTotal,
    QueryDay,
    QueryDeviceDay,
    SearchDay,
    SearchPart,
    Source,
    SourceFigures,
    SourceQueryDay,
)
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


def _days(model, workspace, source: Source | None) -> QuerySet:
    """The days held of what the model keeps."""
    if source is None:
        return SearchDay.objects.in_workspace(workspace)
    kind = next(k for k, (table, _split) in kinds.TABLES.items() if table is model)
    return SearchPart.objects.in_workspace(workspace).filter(source=source, kind=kind)


def _of(
    model: type[PageDay] | type[QueryDay] | type[SourceFigures],
    workspace,
    properties: list[Property],
    held: dict[UUID, list[date]] | None = None,
    source: Source | None = None,
) -> QuerySet:
    """An address's day is taken from the most specific of the properties that holds the
    address and has that day imported. A broader one fills in the days it hasn't. With `held`,
    each property has only those days, whatever is imported meanwhile. Tables that hold several
    sources are always read for one `source`, by the days that kind of it is held."""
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
                days = _days(model, workspace, source).filter(property_id=narrower.id).values("day")
            else:
                days = held.get(narrower.id, [])
            mine &= ~(_held_by(narrower.site_url) & Q(day__in=days))
        counted |= mine
    # The foreign keys don't hold a figure's address and query to its workspace: this does.
    own = Q(address__workspace=workspace)
    if hasattr(model, "query"):
        own &= Q(query__workspace=workspace)
    if source is not None:
        own &= Q(source=source)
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


# --- everything else Search Console has (docs/decisions/0081) -----------------------------


def source_days(
    model: type[PageDeviceDay] | type[SourceQueryDay] | type[QueryDeviceDay] | type[AppearanceDay],
    workspace,
    site_id,
    source: Source,
) -> QuerySet:
    """The site's figures of one kind from one source, with nothing counted twice. Those of
    `AppearanceDay` are only ever added up for one appearance: a result can have several."""
    found = _of(model, workspace, of_site(workspace, site_id), source=source)
    return found.filter(scopes_of(workspace, site_id))


def property_totals(
    model: type[PropertyTotal] | type[PropertyDay], workspace, property_id: UUID, source: Source
) -> QuerySet:
    """A property's own figures, as Search Console's chart shows them. For one property only:
    they name no page, so they can't be cut down to a site or added to another property's."""
    return model.objects.in_workspace(workspace).filter(property_id=property_id, source=source)
