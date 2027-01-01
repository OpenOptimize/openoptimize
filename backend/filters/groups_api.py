"""A site's page groups and keyword groups, and how each does. See docs/decisions/0164.

Page groups are seen by all who see the site's pages. Keyword groups are about what people searched
for, which like every Search Console figure is only for owners and admins."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Any, Literal
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest
from ninja import Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from briefs.models import Tag
from googledata import performance, query, sitepages
from googledata.figures import in_scopes
from googledata.models import QueryDay, SearchAddress, SearchQuery, Source, SourceQueryDay
from googledata.performance_api import PerformanceIn, _answering, _asked, _dates
from googledata.properties import of_site
from googledata.sitepages_api import Asked as Standing
from googledata.sitepages_api import NumbersOut, SearchOut, _search
from sites import api as sites_api
from sites.models import Site, SitePage, SiteScope

from . import groups, suggestions, tree
from .models import NAME_MAX, SiteGroup
from .places import matching
from .sql import Compiler

router = Router(auth=django_auth)

SITE_GONE = "Site not found"
GONE = "That group was deleted."
LINES_MOST = tree.VALUES_MOST
LINE_MOST = 2000
SHOWN = 50
Kind = Literal["page", "query"]
_WRITES = {"page": Action.CHANGE, "query": Action.MANAGE}


class RulesIn(Schema):
    kind: Kind
    # As `filters.tree` reads them.
    rules: str = "[]"
    added: list[str] = []
    removed: list[str] = []


class GroupIn(RulesIn):
    name: str
    priority: bool = False


class ChangeIn(Schema):
    """Only what is sent changes."""

    name: str | None = None
    rules: str | None = None
    added: list[str] | None = None
    removed: list[str] | None = None
    priority: bool | None = None


class ListedOut(Schema):
    id: UUID
    kind: Kind
    name: str
    priority: bool
    can_change: bool


class GroupOut(ListedOut):
    rules: str
    added: list[str]
    removed: list[str]


class TagOut(Schema):
    id: UUID
    name: str


class GroupsOut(Schema):
    groups: list[ListedOut]
    # What a page's briefs can be labeled with, which a rule can use.
    tags: list[TagOut]


class FoundOut(Schema):
    # The address or the search.
    name: str
    title: str = ""
    # None for who may not see figures, or without any.
    clicks: int | None = None


class PreviewOut(Schema):
    total: int
    rows: list[FoundOut]


class SuggestionOut(Schema):
    name: str
    rules: str
    count: int
    examples: list[str]


class FiguresOut(Schema):
    id: UUID
    # Pages of the site, or searches Google named on any day.
    count: int | None = None
    now: NumbersOut | None = None
    before: NumbersOut | None = None
    # Why nothing can be said of it.
    problem: str = ""


class AllFiguresOut(Schema):
    rows: list[FiguresOut]
    # None for who may not see figures.
    search: SearchOut | None = None
    # Days of these dates with a part missing. Then nothing is compared.
    missing: int = 0
    # The same for those compared with.
    missing_before: int = 0


def _place(request: HttpRequest, site_id: UUID):
    place = allowed(request, Action.SEE_ALL)
    if not Site.objects.in_workspace(place.workspace).filter(id=site_id).exists():
        raise HttpError(404, SITE_GONE)
    return place


@contextmanager
def _writing(request: HttpRequest, workspace: Workspace, site_id: UUID, action: Action) -> Iterator[None]:
    """The workspace, the person, then the site, as every write that points at one holds them."""
    try:
        with transaction.atomic():
            if not hold_workspace(workspace.id):
                raise HttpError(404, "Workspace not found")
            if not access.held_can(request.user.pk, action, workspace):
                raise HttpError(403, refusal(action))
            try:
                sites_api.hold(workspace.id, site_id)
            except HttpError:
                raise HttpError(404, SITE_GONE) from None
            yield
    except IntegrityError:
        raise HttpError(409, "There is already a group with that name.") from None


def _may(place, kind: str) -> None:
    if not place.allows(_WRITES[kind]):
        raise HttpError(403, refusal(_WRITES[kind]))


def _seen(place, site_id: UUID):
    rows = SiteGroup.objects.in_workspace(place.workspace).filter(site_id=site_id)
    return rows if place.allows(Action.MANAGE) else rows.filter(kind=SiteGroup.Kind.PAGE)


def _name(text: str) -> str:
    name = " ".join(tree.clean(text).split())
    if not name:
        raise HttpError(400, "Give it a name.")
    if len(name) > NAME_MAX:
        raise HttpError(400, f"A name can have up to {NAME_MAX} characters.")
    return name


def _rules(kind: str, text: str) -> Any:
    try:
        read = tree.read(text, tree.RULES[kind])
        tidy = tree.tidy(text or "[]")
    except tree.Refused as e:
        raise HttpError(400, str(e)) from None
    written = [value for part in tree.parts(read) if part.test == "matches" for value in part.values]
    if written:
        # Only Postgres can say whether it reads one, and a group is no use when it doesn't.
        with _answering():
            matching([""], written)
    return tidy


def _lines(texts: list[str]) -> list[str]:
    found = list(dict.fromkeys(line for text in texts if (line := tree.clean(text).strip())))
    if len(found) > LINES_MOST:
        raise HttpError(400, f"A list can have up to {LINES_MOST:,} lines.")
    if any(len(line) > LINE_MOST for line in found):
        raise HttpError(400, f"Each line can have up to {LINE_MOST:,} characters.")
    return found


def _with_something(row: SiteGroup) -> SiteGroup:
    if not groups.rules_of(row) and not row.added:
        raise HttpError(400, "Add a rule, or choose something by hand.")
    return row


def _listed(row: SiteGroup, place) -> dict:
    can = place.allows(_WRITES[row.kind])
    return {"id": row.id, "kind": row.kind, "name": row.name, "priority": row.priority, "can_change": can}


def _out(row: SiteGroup, place) -> dict:
    return {**_listed(row, place), "rules": _said(row.rules), "added": row.added, "removed": row.removed}


def _said(rules: Any) -> str:
    return json.dumps(rules, separators=(",", ":"), ensure_ascii=False)


def _find(place, site_id: UUID, group_id: UUID) -> SiteGroup:
    row = _seen(place, site_id).filter(id=group_id).first()
    if row is None:
        raise HttpError(404, GONE)
    return row


@router.get("/sites/{site_id}/groups", response=GroupsOut)
def list_groups(request: HttpRequest, site_id: UUID):
    """Priorities first, then by name."""
    place = _place(request, site_id)
    rows = _seen(place, site_id).defer("rules", "added", "removed").order_by("kind", "-priority", "name")
    tags = Tag.objects.in_workspace(place.workspace).order_by("name")
    return {"groups": [_listed(row, place) for row in rows], "tags": list(tags.values("id", "name"))}


@router.post("/sites/{site_id}/groups", response={201: GroupOut})
def make(request: HttpRequest, site_id: UUID, payload: GroupIn):
    place = _place(request, site_id)
    _may(place, payload.kind)
    row = _with_something(
        SiteGroup(
            workspace=place.workspace,
            site_id=site_id,
            kind=payload.kind,
            name=_name(payload.name),
            rules=_rules(payload.kind, payload.rules),
            added=_lines(payload.added),
            removed=_lines(payload.removed),
            priority=payload.priority,
        )
    )
    with _writing(request, place.workspace, site_id, _WRITES[payload.kind]):
        row.save(force_insert=True)
    return Status(201, _out(row, place))


@router.post("/sites/{site_id}/groups/preview", response=PreviewOut)
def preview(request: HttpRequest, site_id: UUID, payload: RulesIn):
    """What these rules find now, before they are saved."""
    place = _place(request, site_id)
    _may(place, payload.kind)
    row = SiteGroup(
        workspace=place.workspace,
        site_id=site_id,
        kind=payload.kind,
        rules=_rules(payload.kind, payload.rules),
        added=_lines(payload.added),
        removed=_lines(payload.removed),
    )
    with _answering():
        try:
            find = _pages if payload.kind == "page" else _searches
            return find(place, site_id, row)
        except tree.Refused as e:
            raise HttpError(400, str(e)) from None


@router.get("/sites/{site_id}/groups/suggestions", response=list[SuggestionOut])
def suggest(request: HttpRequest, site_id: UUID, kind: Kind = "page"):
    """Groups to look at, over the newest 28 days. Saving one is up to whoever asked."""
    place = _place(request, site_id)
    _may(place, kind)
    with _answering():
        period = _newest(place, site_id)
        if kind == "page":
            found = suggestions.of_pages(place.workspace, site_id, period)
        elif period is None:
            found = []
        else:
            asked = performance.Asked(Source.WEB, [period])
            found = suggestions.of_searches(place.workspace, site_id, asked, _named(place.workspace, site_id))
    return [{**vars(one), "rules": _said(one.rules)} for one in found]


def _newest(place, site_id: UUID) -> sitepages.Period | None:
    """The newest 28 days, for who may see figures."""
    if not place.allows(Action.MANAGE):
        return None
    stand = sitepages.standing(place.workspace, site_id)
    if stand.first is None or stand.last is None:
        return None
    return sitepages.dates(stand.first, stand.last, "28", "none").periods[0]


def _pages(place, site_id: UUID, row: SiteGroup) -> dict:
    period = _newest(place, site_id)
    places = groups.Places(place.workspace, site_id)
    inside = places.test(row)
    listed = _own(place.workspace, site_id).values_list("page_id", "page__address", "page__title")
    found = [
        (id_, address, title)
        for id_, address, title in listed
        if id_ in places.pages and inside(places.pages[id_])
    ]
    clicks: dict[UUID, int | None] = {}
    if period:
        said = sitepages.figures_by_page(place.workspace, site_id, [period])
        clicks = {id_: said[id_]["clicks"] if id_ in said else 0 for id_, *_ in found}
    found.sort(key=lambda page: (-(clicks.get(page[0]) or 0), page[1]))
    return {
        "total": len(found),
        "rows": [
            {"name": address, "title": title, "clicks": clicks.get(id_)}
            for id_, address, title in found[:SHOWN]
        ],
    }


def _own(workspace: Workspace, site_id: UUID):
    return SitePage.objects.in_workspace(workspace).filter(site_id=site_id, page__excluded=False)


def _named(workspace: Workspace, site_id: UUID):
    """The searches Google named for any address of the site."""
    properties = [p.id for p in of_site(workspace, site_id)]
    found = SearchQuery.objects.in_workspace(workspace).filter(property__in=properties)
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id))
    addresses = SearchAddress.objects.in_workspace(workspace).filter(property__in=properties)
    if not addresses.exclude(in_scopes(scopes, at="")).exists():
        return found
    # A property can hold more than the site, and those searches are of another one.
    here = Q()
    for model in (QueryDay, SourceQueryDay):
        rows = model.objects.in_workspace(workspace).filter(in_scopes(scopes), property__in=properties)
        here |= Q(id__in=rows.values("query_id"))
    return found.filter(here)


def _searches(place, site_id: UUID, row: SiteGroup) -> dict:
    where = Compiler(place.workspace, site_id).in_group(row)
    found = _named(place.workspace, site_id).filter(where)
    total = found.values("query").distinct().count()
    period = _newest(place, site_id)
    if period is None or not total:
        return {"total": total, "rows": [{"name": q} for q in _texts(found)[:SHOWN]]}
    narrow = query.Narrow(needs=frozenset({"query"}), rows=Q(query__in=found.values("id")))
    said = query.ask(
        place.workspace,
        site_id,
        query.Question(
            start=period[0], end=period[1], by=["query"], narrow=narrow, sort="clicks", limit=SHOWN
        ),
    )
    rows = [{"name": found["query"], "clicks": found["clicks"]} for found in said["rows"]]
    # None of them may have been searched for lately, and they are still in it.
    return {"total": total, "rows": rows or [{"name": q, "clicks": 0} for q in _texts(found)[:SHOWN]]}


def _texts(found):
    return found.order_by("query").values_list("query", flat=True).distinct()


@router.get("/sites/{site_id}/groups/figures", response=AllFiguresOut)
def get_figures(request: HttpRequest, site_id: UUID, given: Query[PerformanceIn], kind: Kind = "page"):
    """How each group of a kind did. One that can't be worked out says why, and the rest still show."""
    place = _place(request, site_id)
    rows = list(_seen(place, site_id).filter(kind=kind).order_by("-priority", "name"))
    with _answering():
        if not place.allows(Action.MANAGE):
            return {"rows": _counted(place, site_id, rows)}
        stand, dates = _dates(place.workspace, site_id, given, given.type)
        search = _search(Standing(place.workspace, stand, dates), site_id)
        if dates is None:
            return {"rows": _counted(place, site_id, rows), "search": search}
        asked = _asked(place.workspace, site_id, given.type, dates, given)
        if len(asked.periods) == 1:
            # Dropped when nothing is known of the dates before, so don't say there is one.
            search = {**search, "before": None}
        return {**with_figures(place.workspace, site_id, kind, rows, asked), "search": search}


def _counted(place, site_id: UUID, rows: list[SiteGroup]) -> list[dict]:
    members = _Members(place.workspace, site_id)
    return [members.said(row)[0] for row in rows]


class _Members:
    """Who is in each group, by the ids figures name them by."""

    def __init__(self, workspace: Workspace, site_id: UUID) -> None:
        self.workspace, self.site_id = workspace, site_id
        self.compiler = Compiler(workspace, site_id)
        self.named = _named(workspace, site_id)
        self.own = set(_own(workspace, site_id).values_list("page_id", flat=True))

    def said(self, row: SiteGroup) -> tuple[dict, list[int]]:
        try:
            # Apart, so that one Postgres can't answer leaves the others theirs.
            with query.one_of_many():
                return self._found(row)
        except (query.Refused, tree.Refused) as e:
            return {"id": row.id, "problem": str(e)}, []

    def _found(self, row: SiteGroup) -> tuple[dict, list[int]]:
        if row.kind == SiteGroup.Kind.PAGE:
            found = self.compiler.places.of(row)
            return {"id": row.id, "count": len(found.pages & self.own)}, found.addresses
        rows = list(self.named.filter(self.compiler.in_group(row)).values_list("id", "query"))
        return {"id": row.id, "count": len({text for _, text in rows})}, [id_ for id_, _ in rows]


def with_figures(
    workspace: Workspace, site_id: UUID, kind: Kind, rows: list[SiteGroup], asked: performance.Asked
) -> dict:
    """All of them from one sum by page or by search, so many groups cost little more than one."""
    needs = asked.narrow.needs | {kind}
    question = asked.question(narrow=replace(asked.narrow, needs=needs))
    said = query.ask(workspace, site_id, question)
    by = {"page": "address_id", "query": "query_id"}[kind]
    found = query.rows_of(workspace, site_id, question)
    # Read whole and not through a cursor, which Postgres never works out with more than one process.
    sums: dict[int, tuple] = {}
    names: list[str] = []
    for row in query.summed(found, asked.periods, by):
        id_ = row.pop(by)
        names = list(row)
        sums[id_] = tuple(value or 0 for value in row.values())
    missing = {*said["days"]["missing"], *said["days"]["never_imported"]} | asked.unknown
    # Not one of the days is in, which isn't none of the clicks.
    unknown = performance.absent(asked, said)
    members = _Members(workspace, site_id)
    out = []
    for row in rows:
        one, ids = members.said(row)
        if "problem" not in one:
            columns = zip(*(sums[id_] for id_ in ids if id_ in sums), strict=True)
            have = defaultdict(int, zip(names, map(sum, columns), strict=False))
            answer = query.answers(have, asked.periods)
            # Fewer days in either would look like a rise or a fall.
            one |= {"now": None if unknown else answer, "before": None if missing else answer["previous"]}
        out.append(one)
    shown = len(missing & sitepages.days_in(asked.periods[:1]))
    return {"rows": out, "missing": shown, "missing_before": len(missing) - shown, "notes": said["notes"]}


@router.get("/sites/{site_id}/groups/{group_id}", response=GroupOut)
def get_group(request: HttpRequest, site_id: UUID, group_id: UUID):
    place = _place(request, site_id)
    return _out(_find(place, site_id, group_id), place)


@router.patch("/sites/{site_id}/groups/{group_id}", response=GroupOut)
def change(request: HttpRequest, site_id: UUID, group_id: UUID, payload: ChangeIn):
    place = _place(request, site_id)
    kind = _find(place, site_id, group_id).kind
    _may(place, kind)
    new: dict[str, Any] = {}
    if payload.name is not None:
        new["name"] = _name(payload.name)
    if payload.rules is not None:
        new["rules"] = _rules(kind, payload.rules)
    for name in ("added", "removed"):
        if (texts := getattr(payload, name)) is not None:
            new[name] = _lines(texts)
    if payload.priority is not None:
        new["priority"] = payload.priority
    with _writing(request, place.workspace, site_id, _WRITES[kind]):
        rows = _seen(place, site_id).select_for_update(of=("self",))
        row = rows.filter(id=group_id).first()
        if row is None:
            raise HttpError(404, GONE)
        for name, value in new.items():
            setattr(row, name, value)
        _with_something(row).save(update_fields=[*new, "updated"])
    return _out(row, place)


@router.delete("/sites/{site_id}/groups/{group_id}", response={204: None})
def delete(request: HttpRequest, site_id: UUID, group_id: UUID):
    place = _place(request, site_id)
    kind = _find(place, site_id, group_id).kind
    _may(place, kind)
    with _writing(request, place.workspace, site_id, _WRITES[kind]):
        _seen(place, site_id).filter(id=group_id).delete()
    return Status(204, None)
