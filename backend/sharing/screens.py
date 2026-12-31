"""What of a site can be shared: one line in `SCREENS` each. See docs/decisions/0232.

To add one, write a function that takes the `View` and what the visitor `Asked`, and gives an
answer in one of the shapes below, or in a new one with its own component in
`frontend/src/components/view/`. The shape is written out and enforced: a field that isn't in it
is never sent. Send figures only through `view.numbers`, which keeps to the ones chosen.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from ninja import Field, Schema

from googledata import exports, performance, sitepages
from googledata.countries import two_letters
from googledata.figures import Counted
from googledata.models import Source
from sites.models import Page

from .shows import Measure, View

PAGE_SIZE = 50
NOT_IN = "The figures for these dates aren’t in, so nothing can be said of them."
QUERIES_GONE = "Google leaves rare searches out, and nobody can tell which ones, so these are too low."


class AskedIn(Schema):
    """All a visitor can ask for. It only narrows, orders or pages what the link shows."""

    range: str = Field("", max_length=40)
    compare: str = Field("", max_length=40)
    # Each word is looked for in every row, so not without end.
    q: str = Field("", max_length=200)
    sort: Literal["", "name", "clicks", "impressions", "ctr", "position"] = ""
    direction: Literal["", "asc", "desc"] = ""
    page: int = Field(1, le=1_000_000)


Numbers = dict[Measure, float | None]


class PointOut(Schema):
    start: date
    end: date
    now: Numbers | None
    before: Numbers | None
    before_start: date | None
    before_end: date | None
    part: bool
    part_before: bool


class DayOut(Schema):
    day: date
    now: Numbers


class ChartOut(Schema):
    now: Numbers | None
    before: Numbers | None
    points: list[PointOut]
    # Days Google may still change. In none of the figures.
    changing: list[DayOut]
    absent: bool
    notes: list[str]


class RowOut(Schema):
    name: str
    # A page's own title, or a country in two letters.
    title: str = ""
    now: Numbers
    before: Numbers | None


class TableOut(Schema):
    rows: list[RowOut]
    total: int
    page: int
    page_size: int
    absent: bool
    notes: list[str]


@dataclass(frozen=True)
class Screen:
    name: str
    # Which component draws it.
    kind: str
    out: type[Schema]
    answer: Callable[[View, AskedIn], dict]
    # Whether it can be shown for a kind of search.
    has: Callable[[Source], bool] = lambda source: True


def chart(view: View, asked: AskedIn) -> dict:
    said = performance.chart(view.workspace, view.site_id, view.asked)
    empty: dict = {"now": None, "before": None, "points": [], "changing": []}
    if said["absent"]:
        return {**empty, "absent": True, "notes": [exports.ABSENT]}
    if never_in(view, 0, said["missing"]):
        return {**empty, "absent": True, "notes": [NOT_IN]}
    return {
        "now": view.numbers(said),
        # Nothing is known of dates that never came in, which is not 0.
        "before": None if never_in(view, 1, said["missing"]) else view.numbers(said["previous"]),
        "points": [
            {
                "start": p.start,
                "end": p.end,
                "now": view.numbers(p.now),
                "before": view.numbers(p.before),
                "before_start": p.before_start,
                "before_end": p.before_end,
                "part": p.part,
                "part_before": p.part_before,
            }
            for p in said["points"]
        ],
        "changing": [{"day": day["day"], "now": view.numbers(day)} for day in said["changing"]],
        "absent": False,
        "notes": _notes(view, said["counted"], said["missing"], said["partial"]),
    }


def never_in(view: View, which: int, missing: Iterable[date]) -> bool:
    """Whether not one day of these dates came in: the first are the link's own, then those they are
    compared with."""
    periods = view.asked.periods[which : which + 1] if view.asked else []
    return bool(periods) and sitepages.days_in(periods) <= set(missing)


def _notes(view: View, counted: str, missing: list[date], partial: bool) -> list[str]:
    """What someone has to know of the figures. Nothing about the setup here."""
    said = _gaps(missing)
    if any(part.on == "query" for part in view.shows.only):
        said.append(QUERIES_GONE)
    elif partial and not missing:
        said.append("Google left some figures out, so these can be too low.")
    if counted == Counted.PAGE and "impressions" in view.measures:
        said.append(exports.BY_PAGE)
    if view.shows.type.endswith("-ai"):
        said.append(exports.AI)
    return said


def _table(by: str) -> Callable[[View, AskedIn], dict]:
    def answer(view: View, asked: AskedIn) -> dict:
        page = max(asked.page, 1)
        # A figure that isn't shown can't order the rows either: the order would give it away.
        shown = asked.sort in ("name", *view.measures)
        sort = asked.sort if shown else ""
        if not sort and by != "dates":
            sort = view.measures[0]
        # Best first: the most clicks, the highest position, A to Z, the newest day.
        down = sort not in ("name", "position")
        if shown and asked.direction:
            down = asked.direction == "desc"
        listed = performance.Listed(
            by=by,
            search=asked.q if by in ("queries", "pages") else "",
            sort=sort,
            descending=down,
        )

        def of(page: int) -> dict:
            at = (page - 1) * PAGE_SIZE
            return performance.table(view.workspace, view.site_id, view.asked, listed, PAGE_SIZE, at)

        found = of(page)
        pages = max(1, -(-found["total"] // PAGE_SIZE))
        if page > pages:
            page, found = pages, of(pages)
        return rows_of(view, by, found, page, PAGE_SIZE)

    return answer


def rows_of(view: View, by: str, found: dict, page: int, size: int) -> dict:
    """A list of Google's figures as `TableOut` has it."""
    if found["absent"] or never_in(view, 0, found["missing"]):
        nothing = {"rows": [], "total": 0, "page": 1, "page_size": size}
        return {**nothing, "absent": True, "notes": [exports.ABSENT if found["absent"] else NOT_IN]}
    titles = _titles(view, [row["name"] for row in found["rows"]]) if by == "pages" else {}
    return {
        "rows": [
            {
                "name": row["name"],
                "title": two_letters(row["name"]) if by == "countries" else titles.get(row["name"], ""),
                "now": view.numbers(row["now"]),
                "before": view.numbers(row["before"]),
            }
            for row in found["rows"]
        ],
        "total": found["total"],
        "page": page,
        "page_size": size,
        "absent": False,
        "notes": _table_notes(by, found["missing"], found["partial"]),
    }


def _table_notes(by: str, missing: list[date], partial: bool) -> list[str]:
    said = _gaps(missing)
    if by == "queries":
        return [*said, exports.RARE]
    return said or ([exports.SOME] if partial else [])


def _gaps(missing: list[date]) -> list[str]:
    if not missing:
        return []
    first, last = missing[0], missing[-1]
    if first == last:
        return [f"{exports.day(first)} is missing, so figures can be too low."]
    between = f"between {exports.day(first)} and {exports.day(last)}"
    return [f"{len(missing)} days {between} are missing, so figures can be too low."]


def _titles(view: View, addresses: list[str]) -> dict[str, str]:
    at = performance.pages_at(view.workspace, view.site_id, addresses)
    pages = Page.objects.in_workspace(view.workspace).filter(id__in=set(at.values()))
    titles = dict(pages.values_list("id", "title"))
    return {address: titles.get(page, "") for address, page in at.items()}


def split(by: str) -> Callable[[Source], bool]:
    return lambda source: by in performance.lists(source)


# In the order they are offered, and shown.
SCREENS: dict[str, Screen] = {
    "chart": Screen("Totals and chart", "chart", ChartOut, chart),
    "queries": Screen("Queries", "table", TableOut, _table("queries"), split("queries")),
    "pages": Screen("Pages", "table", TableOut, _table("pages"), split("pages")),
    "countries": Screen("Countries", "table", TableOut, _table("countries"), split("countries")),
    "devices": Screen("Devices", "table", TableOut, _table("devices"), split("devices")),
    "dates": Screen("Dates", "table", TableOut, _table("dates"), split("dates")),
}


def shown(view_shows) -> list[str]:
    """The screens a link shows. One that has since been taken out of the app is passed over."""
    chosen = set(view_shows.screens)
    return [name for name, screen in SCREENS.items() if name in chosen and screen.has(view_shows.type)]
