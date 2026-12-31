"""The Sites tables as files, with what someone has to know to use them. See docs/decisions/0231."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.utils import timezone

from accounts.models import Workspace
from sharing.tables import Column, day, span
from sites.models import Site

from . import query
from .countries import two_letters
from .models import Source
from .sitepages import Period

FIGURES = [
    Column("Clicks", "count"),
    Column("Impressions", "count"),
    Column("CTR", "percent"),
    Column("Position", "decimal"),
]
_NAMES = {
    "name": "Name",
    "title": "Title",
    "address": "URL",
    "keyword": "Target keyword",
    "keyword_position": "Keyword position",
    "step": "Next step",
    "score": "Content score",
    "score_state": "Scoring",
    "clicks": "Clicks",
    "clicks_change": "Change in clicks",
    "impressions": "Impressions",
    "impressions_change": "Change in impressions",
    "ctr": "CTR %",
    "position": "Position",
    "position_change": "Change in position",
    "queries": "Queries",
}
_OPERATORS = {
    "contains": "contains",
    "not_contains": "doesn’t contain",
    "is": "is",
    "at_least": "at least",
    "at_most": "at most",
}
_CHOICES = {
    "optimise": "Optimize",
    "continue": "Continue",
    "none": "Not scored",
    "old": "Old keyword",
    "current": "Up to date",
}
BY_PROPERTY = "Counted by property, as Search Console’s own chart does it."
BY_PAGE = (
    "Counted by page: two of the site’s pages in one result are two impressions, so there are more than "
    "in Search Console’s own chart."
)
RARE_IDEAS = "Google leaves rare searches out, so none of them are here."
RARE_ON_PAGE = "Google leaves rare searches out, so these rows add up to less than the page’s total."
RARE = "Google leaves rare searches out, so these rows add up to less than the site’s total."
SOME = "Google leaves some figures out of this list, so it can add up to less than the site’s total."
AI = "These figures are part of the overall ones for this kind of search. Never add the two up."
ABSENT = "Google hasn’t given these figures, or they aren’t in yet. That isn’t 0."
ESTIMATE = (
    "Potential clicks are an estimate: the larger of the clicks a page lost and what its target keyword "
    "could bring at position 3, by this site’s own click rate there."
)

NO_ESTIMATE = "There is too little data in this site to estimate potential clicks, so they are left empty."


def figures(positions: bool, compared: bool, after: Iterable[Column] = ()) -> list[Column]:
    own = FIGURES if positions else FIGURES[:-1]
    before = [Column(f"{c.name} before", c.kind) for c in own] if compared else []
    return [*own, *after, *before]


def cells(found: dict | None, positions: bool) -> list[Any]:
    names = query.METRICS if positions else query.METRICS[:-1]
    return [(found or {}).get(name) for name in names]


def site_of(workspace: Workspace, site_id) -> Site:
    return Site.objects.in_workspace(workspace).get(id=site_id)


def facts(site: Site, periods: list[Period] | None, *more: tuple[str, str]) -> list[tuple[str, str]]:
    """What was asked for. Those with nothing to say are left out."""
    said = [("Site", f"{site.name} ({site.home})")]
    if periods:
        said.append(("Dates", span(*periods[0])))
        if len(periods) > 1:
            said.append(("Compared with", span(*periods[1])))
    said += [(name, value) for name, value in more if value]
    return [*said, ("Exported", day(timezone.localdate()))]


def dated(periods: list[Period] | None) -> str:
    """For the name of the file."""
    return f"{periods[0][0]} to {periods[0][1]}" if periods else ""


def search_facts(source: Source, country: str, device: str) -> list[tuple[str, str]]:
    return [
        ("Search type", str(source.label)),
        ("Country", two_letters(country) or country),
        ("Device", device.capitalize()),
    ]


def filters(chosen: Iterable[Any], name: str = "Name") -> str:
    """The filters on a list, as its screen words them."""
    return ", ".join(_filter(f, name) for f in chosen)


def _filter(f: Any, name: str) -> str:
    on = name if f.on == "name" else _NAMES[f.on]
    if f.operator == "between":
        return f"{on} {f.value} to {f.to}"
    return (
        f"{on} {_OPERATORS[f.operator]} {_CHOICES.get(f.value, f.value) if f.operator == 'is' else f.value}"
    )


def left_out(search: dict | None, listed: dict | None = None) -> list[str]:
    """What a screen says above its figures when some are missing. `listed` is a list from
    `performance.table`, which can lack days that the site's totals have."""
    if search is None:
        return []
    if search["state"] == "connect":
        return ["The site has no Search Console property, so it has no figures."]
    if search["period"] is None:
        return ["Google hasn’t given any figures for this site yet."]
    said = []
    if search["problem"]:
        said.append(search["problem"])
    if search["importing"]:
        said.append("Figures were still being imported, so they can be too low.")
    missing, partial = search["missing"], search["partial"]
    if listed is not None:
        days, partial = listed["missing"], listed["partial"]
        missing = {"first": days[0], "last": days[-1], "days": len(days)} if days else None
    if missing:
        first, last, count = missing["first"], missing["last"], missing["days"]
        if count == 1:
            said.append(f"{day(first)} is missing, so figures can be too low.")
        else:
            said.append(
                f"{count} days between {day(first)} and {day(last)} are missing, so figures can be too low."
            )
    elif partial:
        said.append(SOME if listed else "Google left some pages out, so figures can be too low.")
    return said
