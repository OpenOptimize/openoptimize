"""Branded searches and the rest: the site's own brand words, and the two ways of telling them apart.
See docs/decisions/0162. Like every Search Console figure, only for owners and admins."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest
from ninja import Field, Query, Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from googledata import figures, kinds, performance, query, sitepages
from googledata.models import Property, SearchPart, SearchQuery
from googledata.performance_api import ChartOut, PerformanceIn, _answering, _drawn, _needed
from googledata.properties import of_site
from sites import api as sites_api
from sites.models import Site

from . import brands
from .models import BrandWords
from .sql import Compiler, among
from .tree import Group, Part

router = Router(auth=django_auth)

NOT_IN = "Google's data for these searches hasn't been imported for these dates."
SOME_IN = "Google's data for these searches hasn't been imported for every one of these dates."
ELSEWHERE = "Google only classifies branded searches for a whole property, and this site covers part of one."
FILTERED = "Google doesn't tell them apart with these filters."

GONE = "Site not found"
SHOWN = 50
WORDS_MOST = 100
WORD_MOST = 80


class WordsIn(Schema):
    words: list[str]
    never: list[str] = Field(default_factory=list)


class WordsOut(Schema):
    words: list[str]
    never: list[str]
    # From the site's name and address, and not among its words yet. Used only once someone adds them.
    suggested: list[str]


class FoundOut(Schema):
    query: str
    clicks: int
    impressions: int
    # Found only because a spelling mistake is allowed for.
    misspelled: bool


class PreviewOut(Schema):
    # None without figures to look in.
    first: date | None
    last: date | None
    total: int
    # None when what was searched on those days isn't in, which isn't none of it.
    clicks: int | None
    rows: list[FoundOut]


class AmountOut(Schema):
    clicks: int
    impressions: int


class SplitOut(Schema):
    """One way of telling them apart. Without `branded`, `why` says why there is none."""

    by: Literal["words", "google"]
    branded: ChartOut | None = None
    other: ChartOut | None = None
    # What is on neither side. None when it can't be said.
    neither: AmountOut | None = None
    # The first day Google tells them apart, for Google's.
    since: date | None = None
    # Days of these dates with no answer.
    missing: int = 0
    why: str = ""


def _site(request: HttpRequest, site_id: UUID) -> tuple[Workspace, Site]:
    workspace = allowed(request, Action.MANAGE).workspace
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise HttpError(404, GONE)
    return workspace, site


def _read(given: WordsIn) -> tuple[list[str], list[str]]:
    lists = brands.cleaned(given.words), brands.cleaned(given.never)
    for each in lists:
        if len(each) > WORDS_MOST:
            raise HttpError(400, f"Use {WORDS_MOST} lines or fewer in each list.")
        if any(len(word) > WORD_MOST for word in each):
            raise HttpError(400, f"Each line can have up to {WORD_MOST} characters.")
    return lists


def _out(workspace: Workspace, site: Site) -> dict:
    own = BrandWords.objects.in_workspace(workspace).filter(site=site).first()
    words, never = (own.words, own.never) if own else ([], [])
    has = brands.cleaned(words)
    more = brands.cleaned([*has, *brands.suggested(site.name, site.home)])[len(has) :]
    return {"words": words, "never": never, "suggested": more}


@router.get("/sites/{site_id}/brand-words", response=WordsOut)
def get_words(request: HttpRequest, site_id: UUID):
    return _out(*_site(request, site_id))


@router.put("/sites/{site_id}/brand-words", response=WordsOut)
def set_words(request: HttpRequest, site_id: UUID, payload: WordsIn):
    """All of them, in place of those before."""
    workspace, site = _site(request, site_id)
    words, never = _read(payload)
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            raise HttpError(404, "Workspace not found")
        if not access.held_can(request.user.pk, Action.MANAGE, workspace):
            raise HttpError(403, refusal(Action.MANAGE))
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, GONE) from None
        BrandWords.objects.update_or_create(
            workspace=workspace,
            site_id=site_id,
            defaults={"words": words, "never": never},
        )
    return _out(workspace, site)


@router.post("/sites/{site_id}/brand-words/preview", response=PreviewOut)
def preview(request: HttpRequest, site_id: UUID, payload: WordsIn):
    """What these words would find in the newest 28 days, before they are saved."""
    workspace, _ = _site(request, site_id)
    words, never = _read(payload)
    nothing = {"first": None, "last": None, "total": 0, "clicks": 0, "rows": []}
    stand = sitepages.standing(workspace, site_id)
    if stand.first is None or stand.last is None:
        return nothing
    [first, last] = sitepages.dates(stand.first, stand.last, "28", "none").periods[0]
    every = SearchQuery.objects.in_workspace(workspace).filter(property__in=of_site(workspace, site_id))
    ids = brands.matched(every.values_list("id", "query").iterator(), words, never)
    narrow = query.Narrow(needs=frozenset({"query"}), rows=among("query", ids))
    with _answering():
        said = query.ask(
            workspace,
            site_id,
            query.Question(start=first, end=last, by=["query"], narrow=narrow, sort="clicks", limit=SHOWN),
        )
    exact = brands.pattern(words, spellings=False)
    return {
        "first": first,
        "last": last,
        "total": said["total_rows"],
        "clicks": said["matched"] and said["matched"]["clicks"],
        "rows": [
            {**row, "misspelled": not (exact and exact.search(brands.small(row["query"])))}
            for row in said["rows"]
        ],
    }


@router.get("/sites/{site_id}/performance/brand/{by}", response=SplitOut)
def get_split(
    request: HttpRequest, site_id: UUID, by: Literal["words", "google"], given: Query[PerformanceIn]
):
    """Clicks and impressions of branded searches and of the rest, over time."""
    workspace, _ = _site(request, site_id)
    with _answering():
        asked, _last = _needed(workspace, site_id, given)
        return split(workspace, site_id, by, asked)


def split(workspace: Workspace, site_id: UUID, by: str, asked: performance.Asked) -> dict:
    """For the app and the public API alike."""
    if by == "google":
        return _google(workspace, site_id, asked)
    own = BrandWords.objects.in_workspace(workspace).filter(site_id=site_id).first()
    if own is None or not own.words:
        return {"by": by, "why": "Add what people call this site to tell its branded searches apart."}
    compiler = Compiler(workspace, site_id)

    def side(yes: bool) -> query.Narrow:
        return compiler.counted(Group("all", (Part("branded", "is", ("yes" if yes else "no",)),)))

    found = _sides(workspace, site_id, asked, side)
    if _absent(found):
        return {"by": by, "why": NOT_IN}
    return {"by": by, **found}


def _google(workspace: Workspace, site_id: UUID, asked: performance.Asked) -> dict:
    said = {"by": "google", "since": kinds.BRAND_SINCE}
    if asked.periods[0][1] < kinds.BRAND_SINCE:
        return {**said, "why": "Google doesn't tell them apart on these dates."}

    def side(yes: bool) -> query.Narrow:
        return query.Narrow(frozenset({"brand"}), Q(brand="branded" if yes else "non_branded"))

    try:
        found = _sides(workspace, site_id, asked, side)
    except query.NotWhole:
        if own := figures.exact(workspace, site_id, of_site(workspace, site_id)):
            return {**said, "why": _none_whole(workspace, own, asked)}
        return {**said, "why": "Google only tells them apart for a whole property, and this site isn't one."}
    except query.Refused as e:
        if str(e) == query.TOO_LONG:
            raise
        if asked.source not in kinds.SOURCES or kinds.Kind.BRAND not in kinds.SOURCES[asked.source].kinds:
            return {**said, "why": "Google doesn't tell them apart for this kind of search."}
        return {**said, "why": FILTERED}
    none = not any(found[side]["now"]["impressions"] for side in ("branded", "other"))
    if _absent(found) or (none and found["missing"]):
        # Absent with no day missing is one Google refused.
        if not found["missing"] and (asked.narrow.needs or asked.country or asked.device):
            return {**said, "why": FILTERED}
        if performance.filling(workspace, site_id) or (
            found["missing"] and not _asked_for(workspace, site_id, asked)
        ):
            return {**said, "why": NOT_IN}
        return {
            **said,
            "why": "Google hasn't classified any searches as branded for these dates. "
            "Sites with few searches may not get this.",
        }
    return {**said, **found}


def _none_whole(workspace: Workspace, properties: set[UUID], asked: performance.Asked) -> str:
    """Why none of the properties that are the whole site can answer for these dates."""
    kind = kinds.Kind.BRAND_QUERY if "query" in asked.narrow.needs else kinds.Kind.BRAND
    periods = [(max(first, kinds.BRAND_SINCE), last) for first, last in asked.periods]
    rows = list(Property.objects.in_workspace(workspace).filter(id__in=properties))
    covers = [figures.coverage(workspace, [row], asked.source, kind, periods) for row in rows]
    if not any(cover.held for cover in covers):
        return NOT_IN
    return SOME_IN if any(cover.missing for cover in covers) else ELSEWHERE


def _asked_for(workspace: Workspace, site_id: UUID, asked: performance.Asked) -> bool:
    """Whether Google ever answered for these dates, if only with nothing."""
    parts = SearchPart.objects.in_workspace(workspace).filter(
        property__in=of_site(workspace, site_id), source=asked.source, kind__in=kinds.BRAND
    )
    return parts.filter(day__range=asked.periods[0]).exists()


def _absent(found: dict) -> bool:
    """Whether either side has no day at all, which isn't none of the searches."""
    return any(found[side]["absent"] for side in ("branded", "other"))


def _sides(
    workspace: Workspace, site_id: UUID, asked: performance.Asked, side: Callable[[bool], query.Narrow]
) -> dict:
    def chart(extra: query.Narrow) -> dict:
        narrow = replace(
            asked.narrow, needs=asked.narrow.needs | extra.needs, rows=asked.narrow.rows & extra.rows
        )
        found = performance.chart(workspace, site_id, replace(asked, narrow=narrow))
        if found["lacking"]:
            # Fewer days in either would look like a rise or a fall.
            found["previous"] = None
        return _drawn({**found, "changing": []})

    branded, other = chart(side(True)), chart(side(False))
    days = sitepages.days_in(asked.periods[:1])
    missing = [d for d in branded["lacking"] if d in days]
    return {
        "branded": branded,
        "other": other,
        "neither": _neither(workspace, site_id, asked, branded, other) if not missing else None,
        "missing": len(missing),
    }


def _neither(workspace: Workspace, site_id: UUID, asked: performance.Asked, *sides: dict) -> dict | None:
    """The searches Google wouldn't name, or wouldn't put on a side. Only against a total counted the
    same way, of the same days."""
    if "query" in asked.narrow.needs:
        # Then the total is of named searches alone.
        return None
    whole = performance.chart(workspace, site_id, asked)
    if whole["rare_left_out"]:
        # Google left them out of the total too, as with a country.
        return None
    if any(s["absent"] or s["partial"] or s["counted"] != whole["counted"] for s in (whole, *sides)):
        return None
    left = {m: whole[m] - sum(s["now"][m] for s in sides) for m in ("clicks", "impressions")}
    return left if min(left.values()) >= 0 else None
