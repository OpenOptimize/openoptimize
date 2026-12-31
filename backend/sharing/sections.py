"""What a report can be built from: one line in `SECTIONS` each. See docs/decisions/0233.

To add one, write a function that takes the `View` and the `Section`, and gives an answer in one of the
shapes here or in `screens.py`, or in a new one with its own component in
`frontend/src/components/report/`. As with a link's screens, a field that isn't in the shape is
never sent, and figures go only through `view.numbers`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from html import unescape
from typing import Any
from uuid import UUID

from django.db.models import F, QuerySet
from django.utils.html import strip_tags
from ninja import Field, Schema

from accounts.models import Workspace
from googledata import performance
from googledata.importing import GOOGLE_ZONE
from googledata.models import Source
from publishing.models import PublishAttempt
from sites.addresses import page_key
from sites.finding import Rules
from sites.models import SiteScope

from .models import SiteReport
from .screens import SCREENS, AskedIn, Numbers, TableOut, rows_of, split
from .shows import Only, View, reads

ROWS_MOST = 50
SECTIONS_MOST = 20
PUBLISHED_MOST = 100
UNEVEN = "The two sets of dates aren’t the same length, so nothing can be said to have risen or fallen."
UNKNOWN = (
    "There are no figures for the dates it is compared with, so nothing can be said to have risen or fallen."
)
TOO_FEW = "Too many of these days are missing to say what rose or fell."
# Of either set of dates.
MISSING_MOST = 0.1
NO_CHANGE = "This needs clicks, and dates to compare with."


class Section(Schema):
    kind: str = Field(max_length=40)
    # Shown instead of its own name.
    heading: str = Field("", max_length=120, pattern=r"^[^\x00]*$")
    # How many rows, for a list.
    rows: int = Field(10, ge=1, le=ROWS_MOST)
    # What someone wrote, for a note. Plain text.
    text: str = Field("", max_length=5000, pattern=r"^[^\x00]*$")


class TotalsOut(Schema):
    now: Numbers | None
    before: Numbers | None
    absent: bool
    notes: list[str]


class PublishedRow(Schema):
    title: str
    address: str
    day: date
    # Whether it was there before, and was changed.
    updated: bool


class PublishedOut(Schema):
    rows: list[PublishedRow]
    total: int
    notes: list[str]


class KeptRow(PublishedRow):
    # Which it is, to look up what it is called now. Never sent.
    publication: UUID
    post: int


class PublishedKept(PublishedOut):
    rows: list[KeptRow]


@dataclass(frozen=True)
class Kind:
    name: str
    # Which component draws it.
    draws: str
    out: type[Schema] | None = None
    answer: Callable[[View, Section], dict] | None = None
    has: Callable[[Source], bool] = lambda source: True
    # Whether someone chooses how many rows.
    listed: bool = False
    # Whether it says what rose or fell.
    change: bool = False
    # Its shape here, when that has more than is sent.
    kept: type[Schema] | None = None
    # What of an answer kept earlier may still be said.
    still: Callable[[SiteReport, list[Only], dict], dict] | None = None


def _totals(view: View, section: Section) -> dict:
    said = SCREENS["chart"].answer(view, AskedIn())
    return {name: said[name] for name in ("now", "before", "absent", "notes")}


def _chart(view: View, section: Section) -> dict:
    return SCREENS["chart"].answer(view, AskedIn())


def _top(by: str) -> Callable[[View, Section], dict]:
    def answer(view: View, section: Section) -> dict:
        sort = view.measures[0]
        listed = performance.Listed(by=by, sort=sort, descending=sort != "position")
        found = performance.table(view.workspace, view.site_id, view.asked, listed, section.rows, 0)
        return rows_of(view, by, found, 1, section.rows)

    return answer


def _moved(by: str, show: str) -> Callable[[View, Section], dict]:
    def answer(view: View, section: Section) -> dict:
        asked = view.asked
        if asked is None or len(asked.periods) < 2:
            return _nothing(section, NO_CHANGE)
        if not asked.even:
            return _nothing(section, UNEVEN)
        listed = performance.Listed(by=by, show=show)
        found = performance.table(view.workspace, view.site_id, asked, listed, section.rows, 0)
        if not found["reach"].fair:
            return _nothing(section, UNKNOWN)
        # With so many days of either side missing, everything would seem to have moved.
        if any(gap > MISSING_MOST for gap in found["gaps"]):
            return _nothing(section, TOO_FEW)
        return rows_of(view, by, found, 1, section.rows)

    return answer


def _nothing(section: Section, why: str) -> dict:
    return {"rows": [], "total": 0, "page": 1, "page_size": section.rows, "absent": True, "notes": [why]}


def _published(view: View, section: Section) -> dict:
    """Pages of this site sent from here that are public. Nothing of the brief behind one."""
    start, end = view.asked.periods[0]
    sent = PublishAttempt.objects.in_workspace(view.workspace).filter(error="", finished__isnull=False)
    # Those that began here. The rest were on the site before this was used for them.
    # One that stopped to ask has made nothing: the post it found can then be linked and updated.
    made = sent.filter(action=PublishAttempt.Action.CREATE, asked="")
    ours = set(made.values_list("publication_id", flat=True))
    tries = (
        _public(sent)
        .order_by("finished")
        .values_list(
            "publication_id", "post_id", "finished", "publication__post_link", "post_link", "sent__title"
        )
    )
    rules = _rules(view.workspace, view.site_id)
    found: dict[Any, dict] = {}
    public: set = set()
    named: dict[Any, dict] = {}
    for publication, post, finished, now, link, title in tries.iterator(chunk_size=500):
        # A draft sent first and made public later is new on the day it was made public.
        new = publication in ours and publication not in public
        public.add(publication)
        # As it is called now, whenever that was: someone may have taken the old name back.
        named[publication] = _named(now or link, title)
        day = finished.astimezone(GOOGLE_ZONE).date()
        if not start <= day <= end:
            continue
        was = found.get(publication)
        # Made and then changed within the dates is still new.
        updated = not new and (was is None or was["updated"])
        first = was["day"] if was and not was["updated"] else day
        found[publication] = {"publication": publication, "post": post, "day": first, "updated": updated}
    listed = [{**row, **named[publication]} for publication, row in found.items()]
    listed = [row for row in listed if _shown(row["address"], rules, view.shows.only)]
    rows = sorted(listed, key=lambda row: (row["day"], row["address"]), reverse=True)
    # Someone reading a report should know how far it goes.
    notes = ["Only what OpenOptimize sent to WordPress and was public straight away."]
    return {"rows": rows[:PUBLISHED_MOST], "total": len(rows), "notes": notes}


def _still_public(report: SiteReport, only: list[Only], answer: dict) -> dict:
    """Without the pages not known to be public now: a report that keeps its figures must not go on
    naming one taken down. Nor one whose brief was deleted, as nothing here then says which it is."""
    sent = _public(PublishAttempt.objects.in_workspace(report.workspace))
    last = sent.filter(publication__in=[row["publication"] for row in answer["rows"]]).order_by("finished")
    named = {
        (str(publication), post): _named(now or link, title)
        for publication, post, now, link, title in last.values_list(
            "publication_id", "post_id", "publication__post_link", "post_link", "sent__title"
        )
    }
    rules = _rules(report.workspace, report.site_id)
    kept = [(row, named.get((row["publication"], row["post"]))) for row in answer["rows"]]
    rows = [{**row, **now} for row, now in kept if now]
    rows = [row for row in rows if _shown(row["address"], rules, only)]
    return {**answer, "rows": rows, "total": answer["total"] - (len(answer["rows"]) - len(rows))}


def _public(sent: QuerySet) -> QuerySet:
    """Sends of a post that is public now. One replaced by another was taken down, or the new one
    would not have been made."""
    return sent.filter(
        post_status="publish", publication__post_status="publish", post_id=F("publication__post_id")
    ).exclude(post_link="")


def _named(address: str, title: str | None) -> dict:
    return {"title": unescape(strip_tags(title or "")), "address": address}


def _rules(workspace: Workspace, site_id: UUID) -> Rules:
    return Rules(list(SiteScope.objects.in_workspace(workspace).filter(site_id=site_id)), [], [], {})


def _shown(address: str, rules: Rules, only: list[Only]) -> bool:
    return _inside(address, rules) and _kept(address, only)


def _inside(address: str, rules: Rules) -> bool:
    if not address.startswith(("https://", "http://")):
        return False
    try:
        _key, host, path = page_key(address)
    except ValueError:
        return False
    return rules.in_scope(host, path)


def _kept(address: str, only: list[Only]) -> bool:
    """Whether the report's own filters by URL let the page through."""
    for part in only:
        if part.on == "page":
            has = reads(part.value.strip()) in reads(address)
            if has != (part.operator == "contains"):
                return False
    return True


# In the order they are offered.
SECTIONS: dict[str, Kind] = {
    "totals": Kind("Headline figures", "totals", TotalsOut, _totals),
    "chart": Kind("Totals and chart", "chart", SCREENS["chart"].out, _chart),
    "queries": Kind("Top queries", "table", TableOut, _top("queries"), split("queries"), True),
    "pages": Kind("Top pages", "table", TableOut, _top("pages"), split("pages"), True),
    "queries_up": Kind(
        "Queries that rose", "table", TableOut, _moved("queries", "growing"), split("queries"), True, True
    ),
    "queries_down": Kind(
        "Queries that fell", "table", TableOut, _moved("queries", "declining"), split("queries"), True, True
    ),
    "pages_up": Kind(
        "Pages that rose", "table", TableOut, _moved("pages", "growing"), split("pages"), True, True
    ),
    "pages_down": Kind(
        "Pages that fell", "table", TableOut, _moved("pages", "declining"), split("pages"), True, True
    ),
    "countries": Kind("Top countries", "table", TableOut, _top("countries"), split("countries"), True),
    "devices": Kind("Devices", "table", TableOut, _top("devices"), split("devices")),
    "published": Kind(
        "What was published", "published", PublishedOut, _published, kept=PublishedKept, still=_still_public
    ),
    "notes": Kind("Notes", "notes"),
}
# What the rows of each list are.
LISTS = {name: name.split("_")[0] for name, kind in SECTIONS.items() if kind.draws == "table"}
