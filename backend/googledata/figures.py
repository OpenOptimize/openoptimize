"""A site's own figures, from every property it uses, with nothing counted twice. Everything
that shows or ranks by Search Console reads it here. See docs/decisions/0071 and 0081.

Never add up what two of these functions give, or one of them for two sources: generative AI
is part of the source it is named for, and pages, searches and devices are the same clicks
split in different ways. A split of pages is never a total either: Google leaves rare searches
out of it (docs/decisions/0088).
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID

from django.db.models import Count, Exists, Max, Min, OuterRef, Q, QuerySet
from django.utils import timezone

from sites.models import SiteScope

from . import kinds
from .models import (
    AppearanceDay,
    Kind,
    OwnQueryDay,
    OwnQueryDeviceDay,
    PageDay,
    PageDeviceDay,
    Property,
    PropertyDay,
    PropertyTotal,
    ProvisionalDay,
    ProvisionalPage,
    QueryDay,
    QueryDeviceDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    Source,
    SourceFigures,
    SourcePageDay,
    SourceQueryDay,
)
from .properties import (
    GOOGLE_ZONE,
    STALE,
    covers,
    domain_of,
    first_day,
    google_today,
    in_use,
    narrowness,
    of_site,
)


def _within(scope: SiteScope, at: str) -> Q:
    """The addresses a scope covers, as `sites.finding.Rules` decides it."""
    under = scope.path if scope.path.endswith("/") else scope.path + "/"
    return Q((f"{at}host", scope.host)) & (
        Q((f"{at}path", scope.path))
        | Q((f"{at}path__startswith", under))
        # A path is kept with its query.
        | Q((f"{at}path__startswith", scope.path + "?"))
    )


def in_scopes(scopes: list[SiteScope], at: str = "address__") -> Q:
    """For figures, which name an address, or with an empty `at` for addresses themselves."""
    inside, outside = Q(pk__in=[]), Q(pk__in=[])
    for scope in scopes:
        if scope.kind == SiteScope.Kind.INCLUDE:
            inside |= _within(scope, at)
        else:
            outside |= _within(scope, at)
    return inside & ~outside


def _held_by(site_url: str) -> Q:
    """The addresses Google counts in this property."""
    domain = domain_of(site_url)
    if domain is None:
        return Q(address__address__startswith=site_url)
    return Q(address__host=domain) | Q(address__host__endswith="." + domain)


def holds(site_url: str, address: str) -> bool:
    """The same, of one address."""
    domain = domain_of(site_url)
    if domain is None:
        return address.startswith(site_url)
    host = urlsplit(address).hostname or ""
    return host == domain or host.endswith("." + domain)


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


def _giving_way(
    workspace, properties: list[Property], held: dict[UUID, list[date]] | None
) -> dict[UUID, set[date]]:
    """The days of web search a property has only part of (docs/decisions/0088) while a
    broader one has the whole. Those are the broader one's, or pages would stay short for as long as
    the narrower can't be read again. `properties` has the most specific first."""
    broader = {
        p.id: [b for b in properties[n + 1 :] if _overlap(p.site_url, b.site_url)]
        for n, p in enumerate(properties)
    }
    if not any(broader.values()):
        return {}
    days = SearchDay.objects.in_workspace(workspace).filter(property__in=properties)
    part = list(days.filter(by_page=False).values_list("property_id", "day"))
    if not part:
        return {}
    whole = days.filter(by_page=True, short=0, capped=False, day__in={day for _p, day in part})
    whole = set(whole.values_list("property_id", "day"))

    def has(prop: Property, day: date) -> bool:
        return (prop.id, day) in whole and (held is None or day in held.get(prop.id, []))

    found: dict[UUID, set[date]] = {}
    for property_id, day in part:
        if any(has(b, day) for b in broader[property_id]):
            found.setdefault(property_id, set()).add(day)
    return found


def _of(
    model: type[PageDay] | type[QueryDay] | type[SourceFigures],
    workspace,
    properties: list[Property],
    held: dict[UUID, list[date]] | None = None,
    source: Source | None = None,
) -> QuerySet:
    """An address's day is taken from the most specific of the properties that holds the
    address and has that day imported. A broader one fills in the days it hasn't. With `held`,
    each property has only those days, whatever is imported meanwhile. A day of web search held in
    part gives way to a whole one (`_giving_way`). Tables that hold several
    sources are always read for one `source`, by the days that kind of it is held."""
    properties = sorted(properties, key=lambda p: narrowness(p.site_url), reverse=True)
    part = _giving_way(workspace, properties, held) if source is None else {}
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
                days = _days(model, workspace, source).filter(property_id=narrower.id)
                days = days.exclude(day__in=gone).values("day")
            else:
                days = [day for day in held.get(narrower.id, []) if day not in gone]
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


# --- everything else Search Console has (docs/decisions/0081) -----------------------------


def source_days(
    model: type[SourcePageDay]
    | type[PageDeviceDay]
    | type[SourceQueryDay]
    | type[QueryDeviceDay]
    | type[AppearanceDay],
    workspace,
    site_id,
    source: Source,
) -> QuerySet:
    """The site's figures of one kind from one source, with nothing counted twice. Only those of
    `SourcePageDay` are whole, and web search has its own in `page_days`. Those of
    `AppearanceDay` are only ever added up for one appearance: a result can have several."""
    found = _of(model, workspace, of_site(workspace, site_id), source=source)
    return found.filter(scopes_of(workspace, site_id))


def property_totals(
    model: type[PropertyTotal] | type[PropertyDay] | type[OwnQueryDay] | type[OwnQueryDeviceDay],
    workspace,
    property_id: UUID,
    source: Source,
) -> QuerySet:
    """A property's own figures, as Search Console's chart and list of queries show them. For
    one property only: they name no page, so they can't be cut down to a site or added to
    another property's. For a site, ask `site_figures`."""
    own = Q(property__workspace=workspace, property_id=property_id, source=source)
    if hasattr(model, "query"):
        own &= Q(query__workspace=workspace)
    return model.objects.in_workspace(workspace).filter(own)


# --- a site's totals and searches ---------------------------------------------------------


class By(StrEnum):
    """What a site's figures are split by, besides the day."""

    NOTHING = "nothing"
    COUNTRY_DEVICE = "country-device"
    QUERY_COUNTRY = "query-country"
    QUERY_DEVICE = "query-device"


class Counted(StrEnum):
    # Google's own figures for the whole property. In most kinds of search, two of its pages in
    # one result are one impression.
    PROPERTY = "property"
    # Added up from pages: two pages in one result are two impressions.
    PAGE = "page"


@dataclass(frozen=True)
class SiteFigures:
    """`counted` says how, so a screen can. The two differ, so never compare one with the other."""

    counted: Counted
    rows: QuerySet
    # Whether the rows can add up to less than the site's total: a split without rare searches, or
    # days whose pages aren't all there. A screen that shows them says so.
    partial: bool
    # Whose own they are, when counted by property.
    property_id: UUID | None = None


# Of each split: the property's own kind, and the kind by page to fall back to.
_KINDS: dict[By, tuple[Kind, Kind]] = {
    By.NOTHING: (Kind.TOTAL, Kind.PAGE_TOTAL),
    By.COUNTRY_DEVICE: (Kind.PROPERTY, Kind.PAGE),
    By.QUERY_COUNTRY: (Kind.OWN_QUERY, Kind.QUERY),
    By.QUERY_DEVICE: (Kind.OWN_QUERY_DEVICE, Kind.QUERY_DEVICE),
}
# Web search by page, and by search and country, is kept apart, and is what everything else shows.
_WEB = {Kind.PAGE_TOTAL: PageDay, Kind.QUERY: QueryDay}
# The rest leave out rare searches, or what Google couldn't put on either side.
WHOLE = (Kind.TOTAL, Kind.PROPERTY, Kind.HOUR)
# From one day to another, both included.
Period = tuple[date, date]


def table(source: Source, kind: Kind) -> type[PageDay] | type[QueryDay] | type[SourceFigures]:
    if source == Source.WEB and kind in _WEB:
        return _WEB[kind]
    return PropertyTotal if kind == Kind.TOTAL else kinds.TABLES[kind][0]


def _in(periods: list[Period]) -> Q:
    found = Q(pk__in=[])
    for first, last in periods:
        found |= Q(day__gte=first, day__lte=last)
    return found


def site_figures(workspace, site_id, source: Source, by: By, first: date, last: date) -> SiteFigures:
    """The site's figures between two days, all counted in one way. The property's own when one
    of its properties covers exactly what the site does and has every day, or else by page.
    Totals of two properties are never added up: they can overlap, and don't say where."""
    own, paged = _KINDS[by]
    found = kind_figures(workspace, site_id, source, own, paged, [(first, last)])
    assert found is not None
    return found


def own_figures(
    workspace, property_id: UUID, source: Source, kind: Kind, periods: list[Period]
) -> SiteFigures:
    """One property's own figures of a kind (`property_totals`)."""
    rows = property_totals(table(source, kind), workspace, property_id, source).filter(_in(periods))
    return SiteFigures(Counted.PROPERTY, rows, kind not in WHOLE, property_id)


def kind_figures(
    workspace, site_id, source: Source, own: Kind | None, paged: Kind | None, periods: list[Period]
) -> SiteFigures | None:
    """The site's figures of one kind in some periods, all counted in one way so they compare: `own`
    as `site_figures` says, or else `paged`. None when neither can be had."""
    properties = of_site(workspace, site_id)
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))
    within = _in(periods)
    by_page = None
    if paged is not None:
        model = table(source, paged)
        named = None if model in (PageDay, QueryDay) else source
        rows = _of(model, workspace, properties, source=named).filter(in_scopes(scopes) & within)
        partial = paged != Kind.PAGE_TOTAL or _lacking(workspace, properties, source, within)
        by_page = SiteFigures(Counted.PAGE, rows, partial)
    likely = [p for p in properties if _same_folder(p.site_url, scopes)]
    if own is None or not likely:
        return by_page
    ids = [p.id for p in properties]
    parts = SearchPart.objects.in_workspace(workspace).filter(within, source=source, property_id__in=ids)
    # Which days each has, read before anything else is: what an import adds meanwhile then only
    # ever leads to counting by page.
    held: dict[UUID, tuple[set[date], set[date]]] = {
        p.id: tuple(
            set(parts.filter(property=p, kind=k).values_list("day", flat=True)) for k in (Kind.TOTAL, own)
        )
        for p in likely
    }
    # Every stored row of this source that names a page, whichever property has it. What is counted
    # leaves out what a narrower property holds, and Google can cut that short or refuse it.
    stored = within & Q(property_id__in=ids)
    seen = [rows.filter(stored) for rows in _naming_pages(workspace, source)]
    known = set(parts.values_list("day", flat=True).distinct())
    if source == Source.WEB:
        days = SearchDay.objects.in_workspace(workspace).filter(stored)
        known |= set(days.values_list("day", flat=True).distinct())
    # Google has some kinds for fewer days, and a day without one is then no reason against it.
    could = None
    if own in kinds.BRAND:
        could = {day for day in known if day >= kinds.BRAND_SINCE}
    elif own in kinds.HOURS:
        could = set(parts.filter(kind__in=kinds.HOURS).values_list("day", flat=True))
    if could is not None:
        known &= could
    here = in_scopes(scopes)
    for prop in likely:
        listed, have = held[prop.id]
        if could is not None:
            listed = listed & could
        if not listed or not listed <= have:
            continue
        # A day it hasn't is only one the site had nothing on if no other property has any of it.
        lacks = known - have
        if lacks and any(found.filter(here, day__in=lacks).exists() for found in seen):
            continue
        if lacks and source == Source.WEB and _unpaged(workspace, properties, lacks):
            continue
        # A site covers `http` beside `https`, and a property one of them. Looked up by address
        # first: most sites have none outside, and the tables are big.
        outside = list(
            SearchAddress.objects.in_workspace(workspace)
            .filter(in_scopes(scopes, at=""))
            .exclude(address__startswith=prop.site_url)
            .values_list("id", flat=True)
        )
        if not outside or not any(found.filter(address__in=outside).exists() for found in seen):
            found = own_figures(workspace, prop.id, source, own, periods)
            return SiteFigures(found.counted, found.rows.filter(day__in=have), found.partial, prop.id)
    return by_page


def _unpaged(workspace, properties: list[Property], days: set[date]) -> set[date]:
    """Those of the days one of the properties has web search on, with its pages still to come. Until
    they do, nobody can say that none of it was the site's: a narrower property that lists nothing
    has `http` or `https` alone, and a site is both."""
    totals = PropertyTotal.objects.in_workspace(workspace).filter(
        property__in=properties, source=Source.WEB, day__in=days, impressions__gt=0
    )
    read = SearchDay.objects.in_workspace(workspace).filter(
        property=OuterRef("property"), day=OuterRef("day")
    )
    return set(totals.filter(~Exists(read)).values_list("day", flat=True))


@dataclass(frozen=True)
class OwnDays:
    """One of the properties that could stand for the whole site, day by day."""

    property: Property
    held: set[date]
    # Those on which its own total isn't the site's.
    unfit: set[date]


def own_days(workspace, site_id, properties: list[Property], first: date, last: date) -> list[OwnDays]:
    """What `kind_figures` asks of a property's own web totals, answered for each day, in the order
    it asks. Between any two days it takes the first property that holds one of them and is unfit
    on none, or else counts by page. A test holds the two together."""
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))
    likely = [p for p in properties if _same_folder(p.site_url, scopes)]
    if not likely:
        return []
    within = Q(property__in=properties, day__gte=first, day__lte=last)
    parts = SearchPart.objects.in_workspace(workspace).filter(within, source=Source.WEB)
    days = SearchDay.objects.in_workspace(workspace).filter(within)
    known = {day for rows in (parts, days) for day in rows.values_list("day", flat=True).distinct()}
    seen = [rows.filter(within) for rows in _naming_pages(workspace, Source.WEB)]
    here = in_scopes(scopes)

    def when(which: Q) -> set[date]:
        return {day for rows in seen for day in rows.filter(which).values_list("day", flat=True).distinct()}

    found = []
    for prop in likely:
        held = set(parts.filter(property=prop, kind=Kind.TOTAL).values_list("day", flat=True))
        lacks = known - held
        outside = list(
            SearchAddress.objects.in_workspace(workspace)
            .filter(in_scopes(scopes, at=""))
            .exclude(address__startswith=prop.site_url)
            .values_list("id", flat=True)
        )
        unfit = when(here & Q(day__in=lacks)) | _unpaged(workspace, properties, lacks) if lacks else set()
        if outside:
            unfit |= when(Q(address__in=outside))
        found.append(OwnDays(prop, held, unfit))
    return found


def exact(workspace, site_id, properties: list[Property]) -> set[UUID]:
    """Those that cover exactly what the site does, so that their own figures can be its own."""
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))
    return {p.id for p in properties if _same_folder(p.site_url, scopes)}


def days_of(workspace, properties: list[Property], source: Source) -> dict[UUID, set[date]]:
    """The final days each of the properties has figures for, whichever kinds of them are in."""
    found: dict[UUID, set[date]] = {p.id: set() for p in properties}
    parts = SearchPart.objects.in_workspace(workspace).filter(property__in=properties, source=source)
    rows = list(parts.filter(kind=Kind.TOTAL).values_list("property_id", "day"))
    if source == Source.WEB:
        days = SearchDay.objects.in_workspace(workspace).filter(property__in=properties)
        rows += days.values_list("property_id", "day")
    for property_id, day in rows:
        found[property_id].add(day)
    return found


def whole_until(workspace, site_id) -> date | None:
    """The newest day of web search that all of the site's properties have, pages and searches too.
    Only those imported whole once count. One with figures on few of its days isn't waited for, as
    Google lists no day it had nothing on, nor is one so far behind that it has stopped."""
    done = [p for p in of_site(workspace, site_id) if p.imported_at is not None]
    rows = SearchDay.objects.in_workspace(workspace).filter(property__in=done)
    for p in done:
        if p.status != Property.Status.DONE and p.stage == Property.Stage.WEB:
            # One under way, stopped or failed read the newest day first, so days before it can be missing.
            rows = rows.exclude(property=p, imported__gt=p.imported_at)
    held: dict[UUID, set[date]] = {}
    for property_id, day in rows.values_list("property_id", "day"):
        held.setdefault(property_id, set()).add(day)
    if not held:
        return None
    newest = max(max(days) for days in held.values())
    least, span = REGULAR
    waited = [
        max(days)
        for days in held.values()
        if max(days) >= newest - FALLEN_BEHIND and sum(d > max(days) - span for d in days) >= least
    ]
    return min(waited, default=newest)


# How far behind a site's other properties one can be and still be coming.
FALLEN_BEHIND = timedelta(days=10)
# Days with figures, of so many, for a property that has some on most days.
REGULAR = 20, timedelta(days=28)
# Google has made a day final by this many days later: two or three, and now and then more.
SETTLED = 5


@dataclass(frozen=True)
class Absent:
    """Days others of a site's properties have, and this one has none of though it could."""

    property: Property
    period: Period
    # It was never asked for these, or not since they were final.
    gone: list[date]
    # It may have had nothing on these, or not be up to them yet.
    unsure: list[date]


def absent(
    workspace,
    site_id,
    properties: list[Property],
    source: Source,
    days: dict[UUID, set[date]],
    periods: list[Period],
) -> list[Absent]:
    """The properties whose figures don't reach all the days that others have: one was added later, or
    has stopped coming in. Google only lists days with figures, so whether a property was only
    quiet is told by when it was imported. A day that others have for all of its pages is no loss."""
    scopes = [
        s
        for s in SiteScope.objects.in_workspace(workspace).filter(site_id=site_id)
        if s.kind == SiteScope.Kind.INCLUDE
    ]
    # Google wouldn't say which days these have, so having none says nothing.
    gaps = SearchGap.objects.in_workspace(workspace).filter(property__in=properties, source=source, kind="")
    refused = set(gaps.values_list("property_id", flat=True))
    held = set().union(*days.values())
    every = {day for day in held if any(first <= day <= last for first, last in periods)}
    found = []
    for prop in properties:
        own = days[prop.id]
        gone, unsure = set(), set()
        for day in every - own:
            if own and min(own) < day < max(own):
                continue
            others = [p for p in properties if day in days[p.id]]
            if _made_up(prop, others, scopes):
                continue
            looked = None if prop.id in refused else _looked(prop, day)
            if looked is None:
                gone.add(day)
            elif not looked:
                unsure.add(day)
        for period in periods:
            first, last = period
            within = [sorted(d for d in some if first <= d <= last) for some in (gone, unsure)]
            if any(within):
                found.append(Absent(prop, period, *within))
    return found


def behind(prop: Property, own: set[date], others: set[date]) -> set[date]:
    """The days after a property's last that others have, and that it can't be known to have had nothing
    on. `never_asked` can't tell for the newest ones, as Google may not have finished them."""
    last = max(own, default=date.min)
    return {day for day in others if day > last and not _looked(prop, day)}


def never_asked(
    workspace,
    site_id,
    properties: list[Property],
    source: Source,
    days: dict[UUID, set[date]],
    periods: list[Period],
) -> set[date]:
    """The days in those periods that none of the properties has figures for, and that Google was
    never asked about: from before the first import reached, since the last one, or between two that
    didn't meet. They are unknown, where any other day not listed was a quiet one. Days so new that
    Google may not have finished them are neither (docs/decisions/0117)."""
    held = set().union(*days.values())
    settled = google_today() - timedelta(days=SETTLED)
    wanted = {
        first + timedelta(days=n)
        for first, last in periods
        for n in range((min(last, settled) - first).days + 1)
    } - held
    if not wanted:
        return set()
    asked = _asked(workspace, properties, source, days, wanted)
    scopes = [
        s
        for s in SiteScope.objects.in_workspace(workspace).filter(site_id=site_id)
        if s.kind == SiteScope.Kind.INCLUDE
    ]
    found = set()
    # The same few properties were asked about most of the days, so each such few is judged once.
    judged: dict[frozenset[UUID], bool] = {}
    for day in wanted:
        by = frozenset(p.id for p in properties if day in asked[p.id])
        if by not in judged:
            others = [p for p in properties if p.id in by]
            judged[by] = all(p.id in by or _made_up(p, others, scopes) for p in properties)
        if not judged[by]:
            found.add(day)
    return found


def _asked(
    workspace, properties: list[Property], source: Source, days: dict[UUID, set[date]], wanted: set[date]
) -> dict[UUID, set[date]]:
    """Which of the wanted days Google was asked about, for each property."""
    gaps = SearchGap.objects.in_workspace(workspace).filter(property__in=properties, source=source, kind="")
    refused = set(gaps.values_list("property_id", flat=True))
    asked: dict[UUID, set[date]] = {}
    for prop in properties:
        own = days[prop.id]
        first, last = (min(own), max(own)) if own else (date.max, date.min)
        known = wanted - _skipped(workspace, prop, wanted)
        asked[prop.id] = {day for day in known if first < day < last}
        if prop.id not in refused:
            since = kinds.SOURCES[source].since
            asked[prop.id] |= {day for day in known if day >= since and _looked(prop, day) is not None}
    return asked


def unfinished(days: dict[UUID, set[date]], periods: list[Period]) -> set[date]:
    """The days after the last that came in which Google may not have finished: nobody can say yet."""
    newest = max(set().union(*days.values()), default=date.min)
    after = max(newest, google_today() - timedelta(days=SETTLED))
    return {
        after + timedelta(days=n)
        for _first, last in periods
        for n in range(1, (last - after).days + 1)
        if after + timedelta(days=n) >= _first
    }


def knows(held: set[date], lost: set[date], late: set[date], period: Period) -> bool:
    """Whether there is anything to say of a period: a day of it came in, or all that Google has
    finished with was asked about and was quiet. One quiet day says nothing of a lost one."""
    first, last = period

    def within(days: set[date]) -> int:
        return sum(first <= day <= last for day in days)

    return bool(within(held)) or (not within(lost) and within(late) < (last - first).days + 1)


def known_by(
    workspace,
    properties: list[Property],
    source: Source,
    kind: Kind,
    days: dict[UUID, set[date]],
    periods: list[Period],
) -> list[set[UUID]]:
    """For each of the periods, the properties there is anything to say of. What only another has says
    nothing of their pages."""
    listed, held = _listed_and_held(workspace, properties, source, kind, periods)
    every = {first + timedelta(days=n) for first, last in periods for n in range((last - first).days + 1)}
    asked = _asked(workspace, properties, source, days, every)
    late = unfinished(days, periods)
    found: list[set[UUID]] = [set() for _period in periods]
    for prop in properties:
        own = {day for id_, day in held if id_ == prop.id}
        lacks = {day for id_, day in listed - held if id_ == prop.id}
        lost = lacks | (every - days[prop.id] - asked[prop.id] - late)
        for known, period in zip(found, periods, strict=True):
            if knows(own, lost, late - own, period):
                known.add(prop.id)
    for known in found:
        # A broader one fills in the days a narrower one hasn't.
        broad = [p for p in properties if p.id in known]
        known |= {p.id for p in properties if any(_overlap(p.site_url, b.site_url) for b in broad)}
    return found


def could_hold(site_url: str, host: str, path: str) -> bool:
    """Whether Google counts the address in this property. Its scheme is passed over."""
    domain = domain_of(site_url)
    if domain is not None:
        return host == domain or host.endswith("." + domain)
    parts = urlsplit(site_url)
    return parts.hostname == host and path.startswith(parts.path)


def _skipped(workspace, prop: Property, days: set[date]) -> set[date]:
    """Those of the days that no import of the property is known to have reached, though an earlier one
    had begun by then. An import someone starts can go back a month only, and so leave a gap after a
    long stop. Each asks about every source, so what it listed of any tells how far it went."""
    parts = SearchPart.objects.in_workspace(workspace).filter(property=prop, kind=Kind.TOTAL)
    listed = list(parts.values_list("day", "imported"))
    # Days from before totals were kept. Others can have been read again since.
    older = SearchDay.objects.in_workspace(workspace).filter(property=prop)
    listed += older.exclude(day__in={day for day, _when in listed}).values_list("day", "imported")
    # By the day of each import, the first and the last day it is known to have asked for.
    spans: dict[date, tuple[date, date]] = {}
    oldest = date.max
    for day, when in listed:
        at = when.astimezone(GOOGLE_ZONE).date()
        first, last = spans.get(at) or _month_to(at)
        spans[at] = min(first, day), max(last, day)
        oldest = min(oldest, day)
    # The last one too, which may have found nothing new, with those it continued from.
    if prop.imported_at is not None:
        at = prop.imported_at.astimezone(GOOGLE_ZONE).date()
        first, last = spans.get(at) or _month_to(at)
        spans[at] = min(first, prop.unbroken_since or first), last
    joined: list[tuple[date, date]] = []
    for first, last in sorted(spans.values()):
        if joined and first <= joined[-1][1] + timedelta(days=1):
            first, last = joined[-1][0], max(joined.pop()[1], last)
        joined.append((first, last))
    # Before the oldest listed there is only `looked_since` to go by.
    return {
        day
        for day in days
        if day > oldest and not ((n := bisect_right(joined, (day, date.max))) and day <= joined[n - 1][1])
    }


def _month_to(at: date) -> tuple[date, date]:
    """The days an import asks for at least: a month back, up to the last that was final by then."""
    return first_day(at, 1), at - timedelta(days=SETTLED)


def _looked(prop: Property, day: date) -> bool | None:
    """Whether an import has asked Google for the day once it was final. False when it may have,
    and None when it hasn't."""
    since = prop.looked_since
    if prop.imported_at is None or since is None or day < since:
        return None
    age = (prop.imported_at.astimezone(GOOGLE_ZONE).date() - day).days
    return True if age >= SETTLED else False if age > 0 else None


def _made_up(prop: Property, others: list[Property], scopes: list[SiteScope]) -> bool:
    """Whether the others have every page the property could have for the site."""
    if not others:
        return False

    def has(other: Property, scope: SiteScope) -> bool:
        domain = domain_of(other.site_url)
        if domain is not None:
            return scope.host == domain or scope.host.endswith("." + domain)
        parts, own = urlsplit(other.site_url), urlsplit(prop.site_url)
        # Another scheme is another address. A domain has both, and what counts of it is on `https`.
        if parts.scheme != ("https" if domain_of(prop.site_url) is not None else own.scheme):
            return False
        under = scope.path if scope.path.endswith("/") else scope.path + "/"
        return parts.hostname == scope.host and under.startswith(parts.path)

    if any(_overlap(prop.site_url, o.site_url) for o in others):
        return True
    return all(any(has(o, s) for o in others) for s in scopes if covers(prop.site_url, [s]))


def refused(workspace, properties: list[Property], source: Source) -> set[Kind]:
    """The kinds of a source's figures Google wouldn't give when asked, and never has. They are not
    missing: there are none to come."""
    own = {"property__in": properties, "source": source}
    gaps = SearchGap.objects.in_workspace(workspace).filter(**own, why=SearchGap.Why.REFUSED).exclude(kind="")
    said = {Kind(kind) for kind in gaps.values_list("kind", flat=True)}
    if not said:
        return said
    parts = SearchPart.objects.in_workspace(workspace).filter(**own, kind__in=said)
    return said - {Kind(kind) for kind in parts.values_list("kind", flat=True).distinct()}


def unknown(workspace, properties: list[Property], source: Source, kind: Kind, held: set[date]) -> set[date]:
    """The days of branded searches held with none told apart: Google didn't say, which isn't none."""
    own = {"property__in": properties, "source": source, "day__in": held}
    parts = SearchPart.objects.in_workspace(workspace).filter(**own, kind=kind)
    # By search or page there can be none only because all were rare. The plain split says.
    said = set()
    for each in {kind, Kind.BRAND}:
        rows = table(source, each).objects.in_workspace(workspace).filter(**own)
        said |= set(rows.values_list("property_id", "day").distinct())
    return {
        day for property_id, day in parts.values_list("property_id", "day") if (property_id, day) not in said
    }


def days_with_any(workspace, site_id, properties: list[Property], source: Source, days: set[date]) -> set:
    """Those of the days on which the site itself had figures, by any of the properties. A broader one
    has days on which only another part of its domain did."""
    if not days:
        return set()
    here = scopes_of(workspace, site_id) & Q(property__in=properties, day__in=days)
    found = set()
    for rows in _naming_pages(workspace, source):
        found |= set(rows.filter(here).values_list("day", flat=True).distinct())
    return found


def _naming_pages(workspace, source: Source) -> list[QuerySet]:
    """Every stored row of this source that names a page."""
    models = [model for model, _split in kinds.TABLES.values() if hasattr(model, "address")]
    found = [m.objects.in_workspace(workspace).filter(source=source) for m in models]
    if source == Source.WEB:
        found += [m.objects.in_workspace(workspace) for m in (PageDay, QueryDay)]
    return found


@dataclass(frozen=True)
class Span:
    first: date
    last: date
    days: int


def spans(workspace, properties: list[Property]) -> dict[tuple[Source, Kind], Span]:
    """From when to when each kind is held, by any of the properties."""
    counted = {"first": Min("day"), "last": Max("day"), "count": Count("day", distinct=True)}
    parts = SearchPart.objects.in_workspace(workspace).filter(property__in=properties)
    found = {
        (Source(row["source"]), Kind(row["kind"])): Span(row["first"], row["last"], row["count"])
        for row in parts.order_by().values("source", "kind").annotate(**counted)
    }
    web = SearchDay.objects.in_workspace(workspace).filter(property__in=properties).aggregate(**counted)
    for kind in _WEB:
        found.pop((Source.WEB, kind), None)
        if web["count"]:
            found[Source.WEB, kind] = Span(web["first"], web["last"], web["count"])
    return found


def listed_days(workspace, properties: list[Property], source: Source) -> set[date]:
    """The final days any of the properties has figures for."""
    return set().union(*days_of(workspace, properties, source).values())


@dataclass(frozen=True)
class Coverage:
    held: set[date]
    # Those one of the properties has figures for, and not this kind of them. Another can have the
    # same pages, so this can say so once too often, and never too seldom.
    missing: set[date]
    # Those with less than there was: Google gave no more, or gave far less than its own total.
    cut: set[date]


def _listed_and_held(
    workspace, properties: list[Property], source: Source, kind: Kind, periods: list[Period]
) -> tuple[set[tuple[UUID, date]], set[tuple[UUID, date]]]:
    """The days each property has figures for, and those it has this kind of them for."""
    within = _in(periods)
    parts = SearchPart.objects.in_workspace(workspace).filter(within, property__in=properties, source=source)
    listed = set(parts.filter(kind=Kind.TOTAL).values_list("property_id", "day"))
    rows: QuerySet = parts.filter(kind=kind)
    if source == Source.WEB:
        days = SearchDay.objects.in_workspace(workspace).filter(within, property__in=properties)
        listed |= set(days.values_list("property_id", "day"))
        if kind in _WEB:
            rows = days
    return listed, set(rows.values_list("property_id", "day"))


def coverage(
    workspace, properties: list[Property], source: Source, kind: Kind, periods: list[Period]
) -> Coverage:
    """How whole the figures of a kind are in those periods."""
    listed, held = _listed_and_held(workspace, properties, source, kind, periods)
    within = _in(periods)
    if source == Source.WEB and kind in _WEB:
        rows: QuerySet = SearchDay.objects.in_workspace(workspace)
        less = Q(capped=True)
        if kind == Kind.PAGE_TOTAL:
            less |= Q(by_page=False) | Q(short__gt=0)
    else:
        rows = SearchPart.objects.in_workspace(workspace).filter(source=source, kind=kind)
        less = Q(capped=True) | Q(short=True)
    return Coverage(
        {day for _p, day in held},
        {day for _p, day in listed - held},
        set(rows.filter(within, less, property__in=properties).values_list("day", flat=True)),
    )


def _lacking(workspace, properties: list[Property], source: Source, within: Q) -> bool:
    """Whether any of the properties has a day whose pages aren't all there. Another may have it
    whole, so this can say so once too often, and never too seldom."""
    parts = SearchPart.objects.in_workspace(workspace).filter(property__in=properties, source=source)
    if source == Source.WEB:
        days = SearchDay.objects.in_workspace(workspace).filter(property__in=properties)
        short = days.filter(Q(by_page=False) | Q(short__gt=0) | Q(capped=True))
    else:
        days = parts.filter(kind=Kind.PAGE_TOTAL)
        short = days.filter(Q(short=True) | Q(capped=True))
    has = days.filter(property=OuterRef("property"), day=OuterRef("day"))
    without = parts.filter(~Exists(has), kind=Kind.TOTAL)
    return short.filter(within).exists() or without.filter(within).exists()


# --- days Google hasn't finished with (docs/decisions/0085) ---------------------------------


@dataclass(frozen=True)
class ProvisionalFigures:
    """Figures that can still change, for a reader that asks for them. Whatever shows them says
    which days they are. Nothing else here ever includes one."""

    counted: Counted
    # By day, and by page when counted by page.
    rows: QuerySet
    days: list[date]
    # Those of them Google is still counting. The others are only yet to be made final.
    changing: list[date]
    # Those that may lack pages, as Google had more than it gives, when counted by page.
    capped: list[date]


def provisional_totals(workspace, property_id: UUID, source: Source) -> ProvisionalFigures:
    """A property's own total for each day after its last final one."""
    rows = _early(ProvisionalDay, workspace, source).filter(property_id=property_id)
    return _provisional(workspace, Counted.PROPERTY, rows, [property_id], source)


def provisional_span(workspace, property_ids: list[UUID]) -> dict[UUID, dict]:
    """From when to when each property's web search is provisional, for those that have any."""
    rows = _early(ProvisionalDay, workspace, Source.WEB).filter(property_id__in=property_ids)
    spans = rows.values("property_id").annotate(first=Min("day"), last=Max("day"))
    return {row["property_id"]: {"first": row["first"], "last": row["last"]} for row in spans}


def provisional_figures(workspace, site_id, source: Source, *, pages: bool = False) -> ProvisionalFigures:
    """A site's figures for those days, all counted in one way, chosen as `site_figures` does. An
    address's day is never here while any of the site's properties has it final. With `pages`, by page
    whatever it would choose."""
    properties = of_site(workspace, site_id)
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))
    ids = [p.id for p in properties]
    early: dict[UUID, set[date]] = {i: set() for i in ids}
    final: dict[UUID, set[date]] = {i: set() for i in ids}
    kept = _early(ProvisionalPage, workspace, source).filter(property_id__in=ids)
    for property_id, day in kept.values_list("property_id", "day").distinct():
        early[property_id].add(day)
    held = (
        _days(PageDay, workspace, None) if source == Source.WEB else _days(SourcePageDay, workspace, source)
    )
    asked = {day for days in early.values() for day in days}
    # A day can have a total and no pages.
    asked |= set(
        _early(ProvisionalDay, workspace, source).filter(property_id__in=ids).values_list("day", flat=True)
    )
    # Its own total comes in before its pages do, and `site_figures` can count by that alone.
    totals = SearchPart.objects.in_workspace(workspace).filter(source=source, kind=Kind.TOTAL)
    for found in (held, totals):
        days = found.filter(property_id__in=ids, day__in=asked)
        for property_id, day in days.values_list("property_id", "day"):
            final[property_id].add(day)
    counted = Q(pk__in=[])
    for prop in properties:
        mine = Q(property_id=prop.id, day__in=early[prop.id] - final[prop.id])
        for other in properties:
            if other.id == prop.id:
                continue
            taken = set(final[other.id])
            if narrowness(other.site_url) > narrowness(prop.site_url):
                taken |= early[other.id]
            if taken and (_overlap(other.site_url, prop.site_url) or _overlap(prop.site_url, other.site_url)):
                mine &= ~(_held_by(other.site_url) & Q(day__in=taken))
        counted |= mine
    paged = kept.filter(counted & Q(address__workspace=workspace)).filter(in_scopes(scopes))
    shown = set(paged.values_list("day", flat=True).distinct())
    for prop in () if pages else properties:
        if not _same_folder(prop.site_url, scopes):
            continue
        own = provisional_totals(workspace, prop.id, source)
        # Another of its properties can have one of the days final before this one does.
        settled = {
            d
            for p in properties
            if _overlap(prop.site_url, p.site_url) or _overlap(p.site_url, prop.site_url)
            for d in final[p.id]
        }
        if settled & set(own.days):
            continue
        if own.days and shown <= set(own.days) and not paged.exclude(_held_by(prop.site_url)).exists():
            return own
    return _provisional(workspace, Counted.PAGE, paged, ids, source)


def _early(model: type[ProvisionalDay] | type[ProvisionalPage], workspace, source: Source) -> QuerySet:
    recent = timezone.now() - STALE
    rows = model.objects.in_workspace(workspace).filter(source=source, read__gte=recent)
    return rows.filter(property__workspace=workspace)


def _provisional(
    workspace, counted: Counted, rows: QuerySet, ids: list, source: Source
) -> ProvisionalFigures:
    days = sorted(set(rows.values_list("day", flat=True).distinct()))
    about = _early(ProvisionalDay, workspace, source).filter(property_id__in=ids, day__in=days)
    # Only of the copies these figures are from.
    used = set(rows.values_list("property_id", "day").distinct())
    changing = {row.day for row in about if row.changing and (row.property_id, row.day) in used}
    # Of any of them: one with no page here may have had some among those Google left out.
    capped = {row.day for row in about if row.capped and counted == Counted.PAGE}
    return ProvisionalFigures(counted, rows, days, sorted(changing), sorted(capped))


def _same_folder(site_url: str, scopes: list[SiteScope]) -> bool:
    """Whether the property and the site are the same folder of one host. A domain property never
    is: it has every subdomain, and a site has the hosts it names. Nor is an address that doesn't
    end in a slash: `/au` has `/australia` too."""
    if domain_of(site_url) is not None or not site_url.endswith("/"):
        return False
    parts = urlsplit(site_url)
    host, under = parts.hostname or "", parts.path

    def slashed(path: str) -> str:
        return path if path.endswith("/") else path + "/"

    gone = [(s.host, s.path) for s in scopes if s.kind == SiteScope.Kind.EXCLUDE]
    # A folder taken out whole again adds nothing. Taking out `/us/` leaves `/us` in.
    includes = [
        s
        for s in scopes
        if s.kind == SiteScope.Kind.INCLUDE
        and not any(s.host == h and (s.path == p or s.path.startswith(slashed(p))) for h, p in gone)
    ]
    paths = [slashed(s.path) for s in includes if s.host == host]
    # One that takes out part of another host or folder changes nothing here.
    out = [slashed(path) for other, path in gone if other == host]
    return (
        under in paths
        and len(paths) == len(includes)
        and all(path.startswith(under) for path in paths)
        and not any(path.startswith(under) or under.startswith(path) for path in out)
    )
