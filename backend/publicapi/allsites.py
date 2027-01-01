"""The public API's sites side by side: All sites, its groups, what needs attention, what rose and
fell across sites, and moves (docs/decisions/0227). Read only.

It says what the app's own screens say, from the same functions. Sites come with their names, and
what a figure leaves out comes in words, as whoever reads this has no screen to look at."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from django.http import HttpRequest
from ninja import Query, Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts.access import Action
from accounts.models import Workspace
from googledata import query
from portfolio import across, attention, counting, groups, moves, reading, totals
from sites.models import Site

from .searchdata import ComparedOut, Day, FiguresOut, PeriodOut, _workspace

router = Router()

Against = Literal["previous", "last_year", "none"]
Left = Literal["inside", "overlaps", "waiting", "stopped", "started", "gaps", "none"]
NO_GROUP = "Group not found"
SLOW = "That took too long. Choose fewer days, or a group of fewer sites."
WHY = {
    "stopped": "its figures end before these dates do",
    "started": "its figures start after these dates do",
    "gaps": "some of these days never came in",
    "none": "it has no figures for these dates",
    "waiting": "it has no figures yet, or they are still being added up",
}


class SiteRef(Schema):
    id: UUID
    name: str


class SiteGroupRow(Schema):
    id: UUID
    name: str
    shared: bool = Field(description="Whether the whole workspace sees it, or only the token's maker.")
    sites: list[SiteRef]


class AllSitesRow(SiteRef):
    home: str
    first: date | None = Field(description="Its first day with figures.")
    last: date | None = Field(description="Its newest day with figures.")
    figures: ComparedOut | None = Field(description="Null when none of these days are known.")
    partial: bool = Field(description="Whether these can be too low.")
    why: str = Field(description="Why there is nothing to compare, or no figures. Empty otherwise.")


class LeftRow(SiteRef):
    why: Left
    said: str = Field(description="The same in words.")


class TotalRow(Schema):
    figures: ComparedOut | None
    partial: bool
    counted: list[SiteRef]
    left_out: list[LeftRow] = Field(description="Sites that aren't in the total, and why.")


class AllSitesAnswer(Schema):
    start: date | None = Field(description="Null before any site has figures.")
    end: date | None
    compared_with: PeriodOut | None
    sites: list[AllSitesRow] = Field(description="Those with a Search Console property.")
    total: TotalRow | None = Field(description="Of the group asked for. There is none without one.")
    notes: list[str] = Field(description="What to know before using these figures, in words.")


class StoppedRow(Schema):
    why: str
    sites: list[SiteRef]


class LostPage(Schema):
    address: str
    clicks: int = Field(description="How many it lost.")


class FallRow(SiteRef):
    start: date
    end: date
    compared_with: PeriodOut
    now: FiguresOut
    previous: FiguresOut
    clicks_lost: int
    beyond_the_season: int = Field(description="Those beyond what it lost at this time last year.")
    lost_last_year_percent: int | None = Field(
        description="The share it lost at this time last year. Null without enough of last year."
    )
    cause: Literal["shown", "clicked", "both"] = Field(
        description="`shown` less often, `clicked` less often when shown, or `both`."
    )
    page: LostPage | None = Field(description="The page that lost most, where that can be told.")


class AttentionAnswer(Schema):
    stopped: list[StoppedRow] = Field(description="Sites whose figures no longer come in.")
    falls: list[FallRow] = Field(description="Worst first.")
    seasonal: list[SiteRef] = Field(
        description="Those that fell at this time last year too, and by little more now."
    )
    notes: list[str]


class PartRow(SiteRef):
    figures: ComparedOut


class MovedRow(Schema):
    name: str = Field(description="The search, or the page's address.")
    clicks: int
    previous: int
    change: int
    sites: list[PartRow]


class SharedRow(Schema):
    query: str
    country: str = Field(description="Three letters, such as `aus`.")
    clicks: int
    impressions: int
    sites: list[PartRow] = Field(
        description="Those with a fifth or more of its impressions. The rest still count in its totals."
    )


class AcrossAnswer(Schema):
    start: date | None
    end: date | None
    compared_with: PeriodOut | None
    changed: list[MovedRow] = Field(description="Empty for `competing`.")
    competing: list[SharedRow] = Field(description="Empty for `searches` and `pages`.")
    total_rows: int
    page: int
    page_size: int
    counted: list[SiteRef]
    left_out: list[LeftRow]
    notes: list[str]


class MoveRow(Schema):
    id: UUID
    old: SiteRef
    new: SiteRef
    moved_on: date


class MovePageRow(Schema):
    old: list[str] = Field(description="Its old addresses, most clicks first.")
    new: str | None
    matched_by: Literal["redirect", "person", "address", ""] = Field(
        description="`person`: someone joined the two under Changes, and the site may not redirect it yet."
    )
    state: moves.State = Field(
        description="`missing`: no new page found. `home`: sent to the new home page. `elsewhere`: sent to "
        "another site. `broken`: the new page doesn't open. `unseen`: Google hasn't shown it yet. `across`: "
        "it has. `waiting`: the new site has no figures from after the move."
    )
    clicks_before: int
    clicks_old_now: int | None
    clicks_new_now: int | None


class MoveAnswer(MoveRow):
    now: PeriodOut | None
    before: PeriodOut | None
    clicks_before: int | None = Field(description="The old site's, in `before`.")
    clicks_old: int | None = Field(description="The old site's, in `now`.")
    clicks_new: int | None = Field(description="The new site's, in `now`.")
    change_last_year_percent: int | None = Field(
        description="How much both changed between the same dates a year before. Null when not known."
    )
    pages_by_state: dict[str, int]
    pages: list[MovePageRow]
    total_rows: int
    page: int
    page_size: int
    notes: list[str]


class Asked(Schema):
    start: Day | None = Field(None, description="With `end`. Left out, the newest 28 days.")
    end: Day | None = None
    compare: Against = "previous"
    group: UUID | None = Field(None, description="Only the sites of this group.")

    def range(self) -> str:
        if (self.start is None) != (self.end is None):
            raise HttpError(400, "Give both `start` and `end`, or neither.")
        if self.start and self.end and self.start > self.end:
            raise HttpError(400, "`start` is after `end`.")
        return f"{self.start}_{self.end}" if self.start else "28"


def _place(request: HttpRequest) -> tuple[Workspace, dict[UUID, Site]]:
    workspace = _workspace(request, Action.MANAGE)
    return workspace, {site.id: site for site in Site.objects.in_workspace(workspace).order_by("name", "id")}


def _held(request: HttpRequest, workspace: Workspace, group_id: UUID | None) -> set[UUID] | None:
    if group_id is None:
        return None
    seen = groups.seen(workspace, request.auth.created_by_id)
    found = next((group for group in seen if group.id == group_id), None)
    if found is None:
        raise HttpError(404, NO_GROUP)
    return set(groups.sites_of(workspace, [found])[found.id])


def _ref(sites: dict[UUID, Site], site_id: UUID) -> dict:
    # One added or deleted since the figures were read has no name here.
    return {"id": site_id, "name": sites[site_id].name if site_id in sites else ""}


def _compared(now: dict | None, before: dict | None) -> dict | None:
    if now is None:
        return None
    if before is None:
        return {**now, "previous": None, "change": None}
    both = now["position"] is not None and before["position"] is not None
    return {
        **now,
        "previous": before,
        "change": {
            "clicks": now["clicks"] - before["clicks"],
            "impressions": now["impressions"] - before["impressions"],
            "position": round(now["position"] - before["position"], 2) if both else None,
        },
    }


def _left(sites: dict[UUID, Site], left: list[totals.Left]) -> list[dict]:
    def said(one: totals.Left) -> str:
        others = ", ".join(_ref(sites, by)["name"] for by in one.by)
        if one.why == "inside":
            return f"already counted in {others}"
        return f"shares pages with {others}" if one.why == "overlaps" else WHY[one.why]

    return [{**_ref(sites, one.site_id), "why": one.why, "said": said(one)} for one in left]


def _days(answer: reading.Answer) -> dict:
    periods = answer.dates.periods if answer.dates else []
    return {
        "start": periods[0][0] if periods else None,
        "end": periods[0][1] if periods else None,
        "compared_with": {"start": periods[1][0], "end": periods[1][1]} if len(periods) > 1 else None,
    }


INSTEAD = {
    "previous": "with the days just before instead",
    "last_year": "with the same dates a year before instead",
}


def _about(asked: Asked, answer: reading.Answer, *, compares: bool = True) -> list[str]:
    """What stands between the question and the answer: figures not in yet, and dates with none."""
    notes = []
    if answer.counting:
        notes.append(
            "Some sites' figures are still being added up, so they are missing or old. Ask again soon."
        )
    if answer.dates is None:
        return [*notes, "No site has figures yet."]
    first, last = answer.dates.first, answer.dates.last
    start, end = answer.dates.periods[0]
    if asked.start and asked.end:
        if asked.end < first or asked.start > last:
            none = f"There are no figures for those dates. They run from {first} to {last}."
            raise HttpError(400, " ".join([none, *notes]))
        if (asked.start, asked.end) != (start, end):
            notes.append(
                f"There are only figures for part of those dates, so these are for {start} to {end}."
            )
    if compares and asked.compare != "none" and answer.dates.compare != asked.compare:
        instead = INSTEAD.get(answer.dates.compare, "with nothing")
        notes.append(
            f"The figures start on {first}, too late for that comparison: these are compared {instead}."
        )
    return notes


@router.get("/site-groups", response=list[SiteGroupRow], summary="List the groups of sites")
def list_groups(request: HttpRequest):
    """Those shared with the workspace, and those only the token's maker sees."""
    workspace, sites = _place(request)
    found = list(groups.seen(workspace, request.auth.created_by_id))
    held = groups.sites_of(workspace, found)
    return [
        {
            "id": group.id,
            "name": group.name,
            "shared": group.shared,
            "sites": [_ref(sites, site_id) for site_id in held[group.id]],
        }
        for group in found
    ]


@router.get("/all-sites", response=AllSitesAnswer, summary="Compare every site over the same dates")
def compare_sites(request: HttpRequest, asked: Query[Asked]):
    """Clicks, impressions, click rate and position in Google web search for each site. With a `group`,
    its total too, which counts no page twice and names the sites it leaves out.

    Sites are never added up without a group: two of them can cover the same pages."""
    workspace, sites = _place(request)
    held, days = _held(request, workspace, asked.group), asked.range()
    counting.nudge(workspace, patient=True)
    try:
        with query.answering(SLOW):
            answer = reading.answer(
                workspace,
                days,
                asked.compare,
                held,
                explicit_dates=asked.start is not None,
                with_points=False,
            )
            total = totals.total(workspace, held, answer) if held is not None else None
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    notes = _about(asked, answer)
    if any(row.unfair for row in answer.rows):
        notes.append("A site that lacks some of these days has no change, and `why` says what it lacks.")
    if any(row.partial for row in answer.rows):
        notes.append("Figures marked `partial` can be too low: Google gave less than all of some days.")
    if held is None:
        notes.append("Don't add sites up: two can cover the same pages. Ask for a group to get a total.")
    return {
        **_days(answer),
        "sites": [
            {
                **_ref(sites, row.id),
                "home": sites[row.id].home if row.id in sites else "",
                "first": row.first,
                "last": row.last,
                "figures": _compared(row.now, row.before),
                "partial": row.partial,
                "why": row.problem or WHY["waiting"] if row.state != "ready" else WHY.get(row.unfair, ""),
            }
            for row in answer.rows
        ],
        "total": total
        and {
            "figures": _compared(total.now, total.before),
            "partial": total.partial,
            "counted": [_ref(sites, site_id) for site_id in total.counted],
            "left_out": _left(sites, total.left),
        },
        "notes": notes,
    }


@router.get("/all-sites/attention", response=AttentionAnswer, summary="See which sites need attention")
def attention_needed(request: HttpRequest, group: UUID | None = None):
    """Sites whose figures stopped coming in, and those that lost many clicks over their own newest 28
    days, less what they lost at this time last year. Sites someone hides in the app are here too."""
    workspace, sites = _place(request)
    held = _held(request, workspace, group)
    counting.nudge(workspace, patient=True)
    try:
        with query.answering():
            found = attention.look(workspace, held)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "stopped": [
            {"why": problem.said, "sites": [_ref(sites, s) for s in problem.sites]}
            for problem in found.problems
        ],
        "falls": [
            {
                **_ref(sites, fall.site_id),
                "start": fall.period[0],
                "end": fall.period[1],
                "compared_with": {"start": fall.against[0], "end": fall.against[1]},
                "now": fall.now,
                "previous": fall.before,
                "clicks_lost": fall.lost,
                "beyond_the_season": fall.beyond,
                "lost_last_year_percent": fall.last_year,
                "cause": fall.cause,
                "page": fall.page and vars(fall.page),
            }
            for fall in found.falls
        ],
        "seasonal": [_ref(sites, site_id) for site_id in found.seasonal],
        "notes": [
            "Small falls are left out, and so are sites without every one of these days, or for which Google "
            "gave less than all of more days than before.",
            "Each site is judged up to its own newest day, so the dates can differ.",
        ],
    }


@router.get("/all-sites/across", response=AcrossAnswer, summary="See what rose and fell across several sites")
def across_sites(
    request: HttpRequest,
    asked: Query[Asked],
    what: Literal["searches", "pages", "competing"] = "searches",
    way: Literal["fell", "rose"] = "fell",
    contains: Annotated[str, Field(max_length=200)] = "",
    page: Annotated[int, Field(ge=1, le=100_000)] = 1,
):
    """The searches or pages whose clicks fell or rose most over all the sites, or those of a `group`,
    with each site's part. `competing` gives searches where two or more of the sites each have a fifth
    or more of the impressions in a country."""
    workspace, sites = _place(request)
    held, days = _held(request, workspace, asked.group), asked.range()
    if what != "competing" and asked.compare == "none":
        raise HttpError(400, "Nothing rises or falls without dates to compare with.")
    counting.nudge(workspace, patient=True)
    try:
        with query.answering(SLOW):
            answer = reading.answer(
                workspace,
                days,
                asked.compare,
                held,
                explicit_dates=asked.start is not None,
                with_points=False,
            )
            chosen = held if held is not None else [row.id for row in answer.rows]
            if what == "competing":
                found = across.competing(workspace, chosen, answer, page, contains.strip())
            else:
                found = across.moved(workspace, chosen, answer, what, way, page, contains.strip())
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    competing = what == "competing"
    notes = _about(asked, answer, compares=not competing)
    if what != "pages":
        notes.append("Google leaves out rare searches, so these don't add up to a site's total.")
    if what == "competing" and found.top:
        notes.append(f"{found.top} more are left out, as every site there averages position 3 or better.")
    if not found.even and answer.dates:
        notes.append("Nothing is said to rise or fall, as there are no earlier figures to compare with.")
    if found.partial:
        notes.append("Google gave less than all of some of these days, so a fall can be only that.")

    def parts(row) -> list[dict]:
        return [{**_ref(sites, s.site_id), "figures": _compared(s.now, s.before)} for s in row.sites]

    return {
        **_days(answer),
        **({"compared_with": None} if competing else {}),
        "changed": []
        if competing
        else [
            {
                "name": row.name,
                "clicks": row.now,
                "previous": row.before,
                "change": row.now - row.before,
                "sites": parts(row),
            }
            for row in found.rows
        ],
        "competing": [
            {
                "query": row.name,
                "country": row.country,
                "clicks": row.clicks,
                "impressions": row.impressions,
                "sites": parts(row),
            }
            for row in found.rows
        ]
        if competing
        else [],
        "total_rows": found.total,
        "page": page,
        "page_size": across.SIZE,
        "counted": [_ref(sites, site_id) for site_id in found.counted],
        "left_out": _left(sites, found.left),
        "notes": notes,
    }


def _move(sites: dict[UUID, Site], move) -> dict:
    return {
        "id": move.id,
        "old": _ref(sites, move.old_id),
        "new": _ref(sites, move.new_id),
        "moved_on": move.moved_on,
    }


@router.get("/site-moves", response=list[MoveRow], summary="List the sites that moved")
def list_moves(request: HttpRequest):
    """Each was added in the app: the old site, the new one and the day. Newest first."""
    workspace, sites = _place(request)
    return [_move(sites, move) for move in moves.listed(workspace)]


# As many as the app shows at a time.
MOVED_SIZE = 50


@router.get("/site-moves/{move_id}", response=MoveAnswer, summary="See how a site move went")
def read_move(
    request: HttpRequest,
    move_id: UUID,
    show: Literal["left", "all"] = "left",
    page: Annotated[int, Field(ge=1, le=100_000)] = 1,
):
    """Clicks of both sites since the move beside the old site's before it, and where each old page went,
    most clicks lost first. `left` gives only the pages that haven't come across."""
    workspace, sites = _place(request)
    move = moves.listed(workspace).filter(id=move_id).first()
    if move is None:
        raise HttpError(404, "Move not found")
    counting.nudge(workspace, patient=True)
    try:
        with query.answering("That took too long. Try again in a minute."):
            found = moves.look(workspace, move)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    counts = Counter()
    for each in found.pages:
        counts[each.state] += len(each.old)
    shown = [p for p in found.pages if show == "all" or p.state not in ("across", "waiting")]
    notes = []
    if found.counting:
        notes.append("The figures are still being added up. Ask again soon.")
    if found.unread:
        notes.append(
            f"{found.unread} old pages haven't been read since the move, so where they lead isn't known."
        )
    if found.partial:
        notes.append("Google gave less than all of some of these days, so clicks can be too low.")
    if found.shared:
        notes.append("The two sites share some pages, whose clicks are in both.")
    also = [_ref(sites, site_id)["name"] for site_id in found.also]
    if also:
        notes.append(
            f"The new site also took over from {', '.join(also)}, so its clicks aren't only from this move."
        )
    split = [_ref(sites, site_id)["name"] for site_id in found.split]
    if split:
        notes.append(f"The old site also moved to {', '.join(split)}, whose clicks aren't counted here.")
    if None in (found.clicks_before, found.clicks_old, found.clicks_new):
        notes.append("Clicks are null where some days are unknown. That isn't zero.")

    def period(days) -> dict | None:
        return days and {"start": days[0], "end": days[1]}

    return {
        **_move(sites, found.move),
        "now": period(found.now),
        "before": period(found.before),
        "clicks_before": found.clicks_before,
        "clicks_old": found.clicks_old,
        "clicks_new": found.clicks_new,
        "change_last_year_percent": found.last_year,
        "pages_by_state": counts,
        "pages": [
            {
                "old": p.old,
                "new": p.to,
                "matched_by": p.by,
                "state": p.state,
                "clicks_before": p.before,
                "clicks_old_now": p.now_old,
                "clicks_new_now": p.now_new,
            }
            for p in shown[(page - 1) * MOVED_SIZE : page * MOVED_SIZE]
        ],
        "total_rows": len(shown),
        "page": page,
        "page_size": MOVED_SIZE,
        "notes": notes,
    }
