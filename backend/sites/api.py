"""Sites in Settings: owners and admins change them, members and viewers look. See
docs/decisions/0053.

Locks follow docs/decisions/0038: workspace -> job -> folder -> tag -> site -> site scope
-> site market -> site source -> brief. Every change to a workspace's sites takes one
advisory lock for that workspace first, so two changes never race over which site is the
default. A brief that points at a site holds the site FOR KEY SHARE before it locks the
brief, so a site being deleted either finishes first (and the brief is refused) or waits.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.http import HttpRequest
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from alerts import runs as alerts
from alerts.models import Alert, Destination, OwnAlert, SiteCheck, Told
from analytics import properties as analytics
from bing import linking as bing_linking
from briefs.models import Brief
from changes import notes as change_notes
from changes import pagelog as page_changes
from changes import seotests_gone as seo_tests
from crawlers import logs as crawler_logs
from engine.serp import LOCATIONS
from filters.models import BrandWords, KeptFilter, SavedFilter, SiteGroup
from googledata import properties as search_console
from googleindex import checking as google_index
from portfolio.models import CountedDay, GroupedSite, SiteChoice, SiteCount, SiteMove
from publishing import holds as publish_holds
from reports.models import FollowedSearch, SavedReport, SearchCount
from sharing.models import LinkEmail, SiteLink, SiteReport
from webvitals import reading as web_vitals
from workspaces.delete import Mixed, check_constraints

from . import addresses, finding, icons, indexing, limits
from .limits import Limits
from .models import (
    ADDRESS_MAX,
    SITE_NAME_MAX,
    DismissedIdea,
    DismissedPage,
    Page,
    PageKeyword,
    PageScore,
    Site,
    SiteMarket,
    SitePage,
    SiteScope,
    SiteSource,
)

router = Router(auth=django_auth)

LANGUAGES = {"en"}
RATE_MIN, RATE_MAX = 0.1, 10.0
GONE = "That site no longer exists. Reload and try again."


class ScopeIn(Schema):
    host: str = Field(min_length=1, max_length=300)
    path: str = Field(default="/", max_length=600)
    kind: str = "include"


class ScopeOut(Schema):
    host: str
    path: str
    kind: str


class MarketIn(Schema):
    country: str = Field(min_length=2, max_length=2)
    language: str = Field(default="en", max_length=8)
    is_primary: bool = False


class MarketOut(Schema):
    country: str
    language: str
    is_primary: bool


class SiteIn(Schema):
    name: str = Field(min_length=1, max_length=SITE_NAME_MAX)
    home: str = Field(min_length=1, max_length=ADDRESS_MAX)
    # With no scope that includes pages, the home page's host and path are one.
    scopes: list[ScopeIn] = []
    markets: list[MarketIn] = Field(min_length=1)
    sitemaps: list[str] = []
    # Page addresses pasted in, one per item.
    pages: list[str] = []
    respect_robots: bool = True
    rate: float = 2.0
    include: list[str] = []
    exclude: list[str] | None = None
    # Sent as true, the site becomes the default. False changes nothing: the default only
    # moves by making another site the default, so an edit made from a stale copy never
    # takes the default back from a site another admin chose meanwhile.
    is_default: bool = False
    # The end every page title shares, stripped before a title names a page. Left out, it is
    # kept as it is; null, it is found again from the titles; text, it is the owner's.
    title_suffix: str | None = Field(default=None, max_length=200)
    # Left out, they stay as they are.
    limits: Limits | None = None


class SiteOut(Schema):
    id: UUID
    name: str
    home: str
    is_default: bool
    scopes: list[ScopeOut]
    markets: list[MarketOut]
    sitemaps: list[str]
    pages: list[str]
    respect_robots: bool
    rate: float
    include: list[str]
    exclude: list[str]
    # How many of the workspace's briefs are written for it.
    briefs: int
    created: datetime
    # Its pages, found from its sitemaps (decision 0053): how many, and what reading every
    # one would cost at most if each needed the paid fallback.
    page_count: int
    read_cost_max: float
    find_status: str
    find_error: str
    find_problems: list[str]
    found_at: datetime | None
    # Reading its pages and profiling them (issue #259): where the last run stands, how many
    # pages it read, failed on or left out, how many the site turned away, and what it cost.
    index_status: str
    index_error: str
    index_total: int
    index_read: int
    index_failed: int
    index_excluded: int
    index_refused: int
    index_cost: float
    indexed_at: datetime | None
    title_suffix: str
    title_suffix_set: bool
    limits: Limits


class SitesOut(Schema):
    can_manage: bool
    sites: list[SiteOut]


class SiteRef(Schema):
    id: UUID
    name: str


# --- reading ------------------------------------------------------------------


def _out(site: Site, children: dict, briefs: int, pages: int) -> dict:
    scopes, markets, sources = children
    return {
        "id": site.id,
        "name": site.name,
        "home": site.home,
        "is_default": site.is_default,
        "scopes": [{"host": s.host, "path": s.path, "kind": s.kind} for s in scopes],
        "markets": [
            {"country": m.country, "language": m.language, "is_primary": m.is_primary} for m in markets
        ],
        "sitemaps": [s.value for s in sources if s.kind == SiteSource.Kind.SITEMAP],
        "pages": [s.value for s in sources if s.kind == SiteSource.Kind.LIST],
        "respect_robots": site.respect_robots,
        "rate": site.rate,
        "include": list(site.include),
        "exclude": list(site.exclude),
        "briefs": briefs,
        "created": site.created,
        "page_count": pages,
        "read_cost_max": float(indexing.estimate(pages)),
        "find_status": site.find_status,
        "find_error": site.find_error,
        "find_problems": list(site.find_problems),
        "found_at": site.found_at,
        "index_status": site.index_status,
        "index_error": site.index_error,
        "index_total": site.index_total,
        "index_read": site.index_read,
        "index_failed": site.index_failed,
        "index_excluded": site.index_excluded,
        "index_refused": site.index_refused,
        "index_cost": float(site.index_cost),
        "indexed_at": site.indexed_at,
        "title_suffix": site.title_suffix,
        "title_suffix_set": site.title_suffix_set,
        "limits": limits.of(site),
    }


def listing(workspace_id) -> list[dict]:
    """The workspace's sites, the default first, then by name. Only this workspace's rows."""
    sites = list(Site.objects.in_workspace(workspace_id).order_by("-is_default", Lower("name"), "id"))
    ids = [s.id for s in sites]
    children: dict[UUID, tuple[list, list, list]] = {s.id: ([], [], []) for s in sites}
    for n, model in enumerate((SiteScope, SiteMarket, SiteSource)):
        rows = model.objects.in_workspace(workspace_id).filter(site_id__in=ids).order_by("position", "id")
        for row in rows:
            children[row.site_id][n].append(row)
    # Counted here, not with GROUP BY: this runs inside the writes too, where every read of
    # briefs has to name the rows it reads (decision 0038's lock-order check).
    counts = Counter(
        Brief.objects.in_workspace(workspace_id).filter(site_id__in=ids).values_list("site_id", flat=True)
    )
    pages = finding.page_counts(workspace_id, ids)
    return [_out(s, children[s.id], counts.get(s.id, 0), pages.get(s.id, 0)) for s in sites]


def _one(workspace_id, site_id: UUID) -> dict:
    found = next((s for s in listing(workspace_id) if s["id"] == site_id), None)
    if found is None:
        raise HttpError(404, GONE)
    return found


def refs(workspace_id, site_ids: Iterable[UUID | None]) -> dict[UUID, dict]:
    """Names and hosts for these sites, by id, for showing on briefs. Only this workspace's sites:
    a row that points at another workspace's site (only a bad import makes one) names none."""
    wanted = {i for i in site_ids if i is not None}
    if not wanted:
        return {}
    rows = Site.objects.in_workspace(workspace_id).filter(id__in=wanted).values("id", "name", "home")
    # The host is for the page-properties preview, which shows a result's address under the site's name.
    return {
        row["id"]: {"id": row["id"], "name": row["name"], "host": urlsplit(row["home"]).hostname or ""}
        for row in rows
    }


# --- checking what was sent -----------------------------------------------------


def _clean(payload: SiteIn) -> dict:
    """Everything the site will hold, checked and put in one form, or a 400 that says
    which field is wrong."""
    name = " ".join(payload.name.split())
    if not name:
        raise HttpError(400, "Enter a name for the site")
    if addresses.has_control(name):
        raise HttpError(400, "A site's name can't contain control characters")
    try:
        home = addresses.page_address(payload.home)
    except addresses.Refused as e:
        raise HttpError(400, f"Home page: {e}") from None

    scopes = []
    raw_scopes = list(payload.scopes)
    if not any(scope.kind == SiteScope.Kind.INCLUDE for scope in raw_scopes):
        # Nothing said what the site covers, only perhaps what it leaves out: it covers its
        # home page and everything under it.
        parts = urlsplit(home)
        # Built without the schema's checks: they would raise a 500 for a long home path, where
        # the checks below give the person a 400 that says what is wrong.
        raw_scopes.insert(
            0, ScopeIn.model_construct(host=parts.hostname or "", path=parts.path or "/", kind="include")
        )
    for scope in raw_scopes:
        if scope.kind not in SiteScope.Kind.values:
            raise HttpError(400, "A scope is either include or exclude")
        try:
            host = addresses.public_host(scope.host)
            path = addresses.scope_path(scope.path)
        except addresses.Refused as e:
            raise HttpError(400, f"Scope {scope.host}{scope.path}: {e}") from None
        if any((host, path) == (s["host"], s["path"]) for s in scopes):
            raise HttpError(400, f"The scope {host}{path} is listed twice")
        scopes.append({"host": host, "path": path, "kind": scope.kind})

    markets = []
    for market in payload.markets:
        country = market.country.upper()
        if country not in LOCATIONS:
            raise HttpError(400, f"{market.country} is not an available country yet")
        language = market.language.lower()
        if language not in LANGUAGES:
            raise HttpError(400, "Only English is available in this release")
        if any((country, language) == (m["country"], m["language"]) for m in markets):
            raise HttpError(400, f"The market {country} {language} is listed twice")
        markets.append({"country": country, "language": language, "is_primary": market.is_primary})
    primaries = sum(m["is_primary"] for m in markets)
    if primaries > 1:
        raise HttpError(400, "Choose one primary market")
    if primaries == 0:
        markets[0]["is_primary"] = True

    sources = []
    for kind, values, label in (
        (SiteSource.Kind.SITEMAP, payload.sitemaps, "Sitemap"),
        (SiteSource.Kind.LIST, payload.pages, "Page"),
    ):
        seen: set[str] = set()
        for raw in values:
            if not raw.strip():
                continue
            try:
                value = addresses.page_address(raw)
            except addresses.Refused as e:
                raise HttpError(400, f"{label} {raw.strip()[:200]}: {e}") from None
            if value not in seen:
                seen.add(value)
                sources.append({"kind": kind, "value": value})

    if not RATE_MIN <= payload.rate <= RATE_MAX:
        raise HttpError(400, f"Read between {RATE_MIN:g} and {RATE_MAX:g} pages a second")
    try:
        include = [addresses.path_pattern(p) for p in payload.include if p.strip()]
        exclude = (
            None
            if payload.exclude is None
            else [addresses.path_pattern(p) for p in payload.exclude if p.strip()]
        )
    except addresses.Refused as e:
        raise HttpError(400, f"Path pattern: {e}") from None

    suffix: tuple[str, bool] | None = None
    if "title_suffix" in payload.model_fields_set:
        given = payload.title_suffix
        if given is not None and addresses.has_control(given):
            raise HttpError(400, "A title ending can't contain control characters")
        suffix = ("", False) if given is None else ("" if not given.strip() else given, True)

    try:
        kept = None if payload.limits is None else limits.changed(payload.limits)
    except limits.Refused as e:
        raise HttpError(400, str(e)) from None

    return {
        "name": name,
        "home": home,
        "title_suffix": suffix,
        "scopes": scopes,
        "markets": markets,
        "sources": sources,
        "respect_robots": payload.respect_robots,
        "rate": payload.rate,
        "include": list(dict.fromkeys(include)),
        "exclude": None if exclude is None else list(dict.fromkeys(exclude)),
        "is_default": payload.is_default,
        "limits": kept,
    }


# --- changing -------------------------------------------------------------------


def _manage(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


def _begin(request: HttpRequest, workspace: Workspace) -> None:
    """Inside the write's transaction, before any other row: the workspace held (new rows
    point at it, decision 0040), the person's role checked again with their membership
    held, then the workspace's one lock for changing sites."""
    if not hold_workspace(workspace.id):
        raise HttpError(404, "Workspace not found")
    if not access.held_can(request.user.pk, Action.MANAGE, workspace):
        raise HttpError(403, refusal(Action.MANAGE))
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"sites {workspace.id}"])


def _lock_sites(workspace: Workspace) -> list[Site]:
    """Every site of the workspace, locked in id order: a change of default touches two."""
    return list(Site.objects.in_workspace(workspace).select_for_update().order_by("id"))


def _write_children(site: Site, cleaned: dict) -> None:
    """Replace the site's scopes, markets and sources, in lock order."""
    for model, rows in (
        (SiteScope, cleaned["scopes"]),
        (SiteMarket, cleaned["markets"]),
        (SiteSource, cleaned["sources"]),
    ):
        old = model.objects.in_workspace(site.workspace_id).filter(site=site)
        held = list(old.select_for_update().order_by("id").values_list("id", flat=True))
        if held:
            gone = model._base_manager.filter(workspace_id=site.workspace_id, id__in=held)
            gone._raw_delete(gone.db)
        model.objects.bulk_create(
            [
                model(workspace_id=site.workspace_id, site=site, position=n, **row)
                for n, row in enumerate(rows)
            ]
        )


def _suffix(cleaned: dict) -> dict:
    if cleaned["title_suffix"] is None:
        return {}
    value, chosen = cleaned["title_suffix"]
    return {"title_suffix": value, "title_suffix_set": chosen}


def _taken(name: str) -> HttpError:
    return HttpError(409, f"There is already a site called {name}")


@router.get("/sites", response=SitesOut)
def list_sites(request: HttpRequest):
    place = allowed(request, Action.SEE_ALL)
    with _snapshot():
        sites = listing(place.workspace.id)
    return {"can_manage": place.allows(Action.MANAGE), "sites": sites}


class IconsOut(Schema):
    # Each site's host, without a leading www, and where its icon is. A site left out has none yet.
    icons: dict[str, str]
    # Whether asking again in a moment may give more.
    waiting: bool


@router.get("/site-icons", response=IconsOut)
def site_icons(request: HttpRequest):
    workspace = allowed(request, Action.SEE_ALL).workspace
    homes = Site.objects.in_workspace(workspace).values_list("home", flat=True)
    return icons.wanted(workspace, [host for home in homes if (host := icons.host_of(home))])


@router.get("/site-icons/{key}", auth=None, include_in_schema=False)
def site_icon(request: HttpRequest, key: UUID):
    """Open to anyone who has the key, so a share link's reader can load it and browsers can keep it."""
    return icons.serve(key)


@contextmanager
def _snapshot() -> Iterator[None]:
    """One moment's view for the queries that make up the list, so a site deleted between
    them is never shown half-gone, beside a default that moved because of it."""
    outer = connection.in_atomic_block
    with transaction.atomic():
        if not outer:
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        yield


@router.post("/sites", response={201: SiteOut})
def create_site(request: HttpRequest, payload: SiteIn):
    workspace = _manage(request)
    cleaned = _clean(payload)
    with transaction.atomic():
        _begin(request, workspace)
        site = _create(workspace, cleaned)
        return Status(201, _one(workspace.id, site.id))


def _create(workspace: Workspace, cleaned: dict) -> Site:
    """Inside a transaction that called `_begin`."""
    sites = _lock_sites(workspace)
    first = not sites
    if cleaned["is_default"] and not first:
        Site.objects.filter(id__in=[s.id for s in sites if s.is_default]).update(is_default=False)
    extra = {} if cleaned["exclude"] is None else {"exclude": cleaned["exclude"]}
    try:
        with transaction.atomic():
            site = Site.objects.create(
                workspace=workspace,
                name=cleaned["name"],
                home=cleaned["home"],
                is_default=first or cleaned["is_default"],
                respect_robots=cleaned["respect_robots"],
                rate=cleaned["rate"],
                include=cleaned["include"],
                **extra,
                **_suffix(cleaned),
            )
    except IntegrityError as e:
        raise _taken(cleaned["name"]) from e
    _write_children(site, cleaned)
    return site


def add(
    request: HttpRequest, workspace: Workspace, wanted: list[SiteIn], then: Callable[[list[Site]], None]
) -> list[dict]:
    """Make every one of these sites and start finding their pages, or make none. `then` runs
    in the same transaction, before anything else can use them."""
    cleaned = [_clean(site) for site in wanted]
    with transaction.atomic():
        _begin(request, workspace)
        # Before the sites are held, as a delete takes them (decision 0071).
        search_console.take_turns(workspace.id)
        made = [_create(workspace, site) for site in cleaned]
        then(made)
        for site in made:
            finding.start(workspace, request.user, site.id)
        return [_one(workspace.id, site.id) for site in made]


@router.put("/sites/{site_id}", response=SiteOut)
def update_site(request: HttpRequest, site_id: UUID, payload: SiteIn):
    workspace = _manage(request)
    cleaned = _clean(payload)
    with transaction.atomic():
        _begin(request, workspace)
        sites = _lock_sites(workspace)
        site = next((s for s in sites if s.id == site_id), None)
        if site is None:
            raise HttpError(404, GONE)
        if cleaned["is_default"] and not site.is_default:
            Site.objects.filter(id__in=[s.id for s in sites if s.is_default]).update(is_default=False)
            site.is_default = True
        site.name = cleaned["name"]
        site.home = cleaned["home"]
        site.respect_robots = cleaned["respect_robots"]
        site.rate = cleaned["rate"]
        site.include = cleaned["include"]
        if cleaned["exclude"] is not None:
            site.exclude = cleaned["exclude"]
        for field, value in _suffix(cleaned).items():
            setattr(site, field, value)
        if cleaned["limits"] is not None:
            site.limits = cleaned["limits"]
        try:
            with transaction.atomic():
                site.save()
        except IntegrityError as e:
            raise _taken(cleaned["name"]) from e
        scopes = SiteScope.objects.in_workspace(workspace).filter(site=site)
        covered = set(scopes.values_list("host", "path", "kind"))
        _write_children(site, cleaned)
        if covered != set(scopes.values_list("host", "path", "kind")):
            # Its figures are other pages' now, whichever day they reach.
            alerts.again(workspace, site.id)
        return _one(workspace.id, site.id)


@router.delete("/sites/{site_id}", response={204: None})
def delete_site(request: HttpRequest, site_id: UUID):
    """Delete the site and keep every brief: they stop being written for it. If it was the
    default, the oldest site left becomes the default. Its publishing connections are
    disconnected: their history and the posts already sent stay."""
    workspace = _manage(request)
    with transaction.atomic():
        _begin(request, workspace)
        search_console.take_turns(workspace.id)
        sites = _lock_sites(workspace)
        site = next((s for s in sites if s.id == site_id), None)
        if site is None:
            raise HttpError(404, GONE)
        # A link before its emails, as when one is changed. Deleted as they were locked.
        links = SiteLink.objects.in_workspace(workspace).filter(site=site)
        held = list(links.select_for_update().order_by("id").values_list("id", flat=True))
        for rows in (LinkEmail.objects.in_workspace(workspace).filter(link__in=held), links):
            rows._raw_delete(rows.db)
        for model in (
            SiteScope,
            SiteMarket,
            SiteSource,
            SitePage,
            PageKeyword,
            PageScore,
            DismissedPage,
            DismissedIdea,
            SiteReport,
            SavedReport,
            FollowedSearch,
            SearchCount,
            SavedFilter,
            KeptFilter,
            BrandWords,
            SiteGroup,
            CountedDay,
            SiteCount,
            SiteChoice,
            GroupedSite,
        ):
            rows = model.objects.in_workspace(workspace).filter(site=site)
            held = list(rows.select_for_update().order_by("id").values_list("id", flat=True))
            gone = model._base_manager.filter(workspace=workspace, id__in=held)
            gone._raw_delete(gone.db)
        moves = SiteMove.objects.in_workspace(workspace).filter(Q(old=site) | Q(new=site))
        held = list(moves.select_for_update().order_by("id").values_list("id", flat=True))
        moves = SiteMove._base_manager.filter(workspace=workspace, id__in=held)
        moves._raw_delete(moves.db)
        change_notes.remove_for_site(workspace, site.id)
        seo_tests.remove_for_site(workspace, site.id)
        publish_holds.remove_for_site(workspace, site.id)
        google_index.leave(workspace, site.id)
        web_vitals.leave(workspace, site.id)
        search_console.leave(workspace, site)
        page_changes.remove_for_site(workspace, site.id)
        crawler_logs.leave(workspace, site)
        analytics.leave(workspace, site)
        bing_linking.leave(workspace, site)
        briefs = Brief.objects.in_workspace(workspace)
        held = list(briefs.select_for_update().filter(site=site).order_by("id").values_list("id", flat=True))
        # `updated` stays: a brief losing its site is not an edit to it.
        briefs.filter(id__in=held).update(site=None)
        # Read before any of them goes, which is when their news still names them.
        alerts, places = (
            list(model.objects.in_workspace(workspace).filter(site=site).values_list("id", flat=True))
            for model in (Alert, Destination)
        )
        going = {
            OwnAlert: Q(site=site),
            SiteCheck: Q(site=site),
            Alert: Q(site=site),
            Destination: Q(site=site),
            # One of these can be for every site, and still have this one's news to tell.
            Told: Q(alert__in=alerts) | Q(destination__in=places),
        }
        for model, theirs in going.items():
            rows = model.objects.in_workspace(workspace).filter(theirs)
            held = list(rows.select_for_update().order_by("id").values_list("id", flat=True))
            gone = model._base_manager.filter(workspace=workspace, id__in=held)
            gone._raw_delete(gone.db)
        # Not through Django's cascade, which would follow the foreign key into any workspace.
        gone = Site._base_manager.filter(workspace=workspace, id=site.id)
        gone._raw_delete(gone.db)
        if site.is_default:
            left = sorted((s for s in sites if s.id != site.id), key=lambda s: (s.created, s.id))
            if left:
                Site.objects.filter(id=left[0].id).update(is_default=True)
        # A row of another workspace still pointing at it (only a bad import makes one) would
        # fail the foreign key at commit. Check now and refuse, so nothing is deleted.
        try:
            check_constraints()
        except Mixed as e:
            raise HttpError(409, "Another workspace still uses this site. Nothing was deleted.") from e
    return Status(204, None)


@router.post("/sites/{site_id}/find-pages", response={202: SiteOut})
def find_pages(request: HttpRequest, site_id: UUID):
    """Queue a run that finds the site's pages from its sitemaps, or leave the one already
    queued or running. Plain reads only: it never spends money."""
    workspace = _manage(request)
    try:
        started = finding.start(workspace, request.user, site_id)
    except finding.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except finding.Busy:
        raise HttpError(409, "The site's pages are being read. Find them again once that's done.") from None
    if not started:
        raise HttpError(404, GONE)
    with _snapshot():
        return Status(202, _one(workspace.id, site_id))


@router.post("/sites/{site_id}/read-pages", response={202: SiteOut})
def read_pages(request: HttpRequest, site_id: UUID, over_budget: bool = False, agreed: Decimal | None = None):
    """Queue a run that reads the site's pages and profiles them, or leave the one already
    queued or running. Plain reads first; a page they can't get is paid for, so it asks first
    when that could take the month over its budget (decision 0050). `over_budget` is the
    go-ahead from an owner or admin who saw that, with `agreed` the most they were shown: a
    go-ahead without it, or a run that could now cost more, is asked about again."""
    workspace = _manage(request)
    try:
        started = indexing.start(workspace, request.user, site_id, go_ahead=over_budget, agreed=agreed)
    except indexing.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except indexing.Busy:
        raise HttpError(409, "The site's pages are still being found. Read them once that's done.") from None
    if not started:
        raise HttpError(404, GONE)
    with _snapshot():
        return Status(202, _one(workspace.id, site_id))


# --- for briefs -----------------------------------------------------------------


def hold(workspace_id, site_id: UUID | None) -> None:
    """Hold the site a brief is about to point at FOR KEY SHARE until the transaction ends,
    or refuse (400) if it is not this workspace's or no longer exists. Call before the
    brief is locked (decision 0038)."""
    if site_id is None:
        return
    table = Site._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT "{table}"."id" FROM "{table}" WHERE "{table}"."workspace_id" = %s '
            f'AND "{table}"."id" = %s FOR KEY SHARE',
            [workspace_id, site_id],
        )
        found = cursor.fetchone() is not None
    if not found:
        raise HttpError(400, "That site no longer exists. Try again, or choose another.")


def page_held(workspace_id, site_id: UUID | None, page_id: UUID) -> UUID:
    """One of the site's pages, held as `hold` holds a site, or a refusal (400)."""
    pages, listed = Page._meta.db_table, SitePage._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT p."id" FROM "{pages}" p WHERE p."workspace_id" = %s AND p."id" = %s AND EXISTS '
            f'(SELECT 1 FROM "{listed}" s WHERE s."page_id" = p."id" AND s."site_id" = %s) '
            "FOR KEY SHARE OF p",
            [workspace_id, page_id, site_id],
        )
        if cursor.fetchone() is None:
            raise HttpError(400, "That page is no longer in the site. Reload and try again.")
    return page_id


def default_held(workspace_id) -> UUID | None:
    """The workspace's default site, held as `hold` holds it, or None if it has no sites.
    For a new brief that names no site of its own.

    The workspace's lock for changing sites is taken shared first, so a change that moves
    or deletes the default finishes before the default is read, or waits for this brief:
    without it the read could wait on the old default, find it no longer the default and
    miss the new one, which its snapshot can't see."""
    table = Site._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock_shared(hashtext(%s))", [f"sites {workspace_id}"])
        cursor.execute(
            f'SELECT "{table}"."id" FROM "{table}" WHERE "{table}"."workspace_id" = %s '
            f'AND "{table}"."is_default" FOR KEY SHARE',
            [workspace_id],
        )
        row = cursor.fetchone()
    return None if row is None else row[0]


def still_there(workspace_id, site_id: UUID | None) -> UUID | None:
    """The site, held as `hold` holds it, if it still exists; otherwise None. For a copy,
    which keeps what it can rather than failing."""
    try:
        hold(workspace_id, site_id)
    except HttpError:
        return None
    return site_id
