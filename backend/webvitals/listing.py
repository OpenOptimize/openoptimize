"""How a site's pages stand on Core Web Vitals, and what part of its clicks goes to those that pass.
See docs/decisions/0199.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, get_args
from uuid import UUID

from accounts.models import Workspace
from briefs.models import Schedule
from googledata import pages as search_pages
from googleindex import checking as google_index
from sites.models import Site

from . import crux, reading
from .models import Form, Measured, PageVitals, SiteVitals, VitalsCheck

# `unsure` when Google has too little to say, `none` when it has nothing, and `unknown` when it
# hasn't answered yet.
State = Literal["passes", "fails", "unsure", "none", "unknown"]
STATES: tuple[State, ...] = get_args(State)
Sort = Literal["title", "clicks", "lcp", "inp", "cls"]


@dataclass
class Row:
    id: UUID
    address: str
    title: str
    # None without Search Console figures.
    clicks: int | None = None
    known: dict[str, Measured] = field(default_factory=dict)

    def state(self, form: str) -> str:
        return state_of(self.known.get(form))

    def value(self, sort: str, form: str) -> Any:
        if sort == "title":
            return (self.title or self.address).casefold()
        if sort == "clicks":
            return self.clicks
        return getattr(self.known.get(form), sort, None)


def state_of(known: Measured | None) -> str:
    if known is not None and known.checked is None and known.error == reading.BAD_ADDRESS:
        # Google answered: it has nothing for an address it doesn't take.
        return "none"
    if known is None or known.checked is None:
        return "unknown"
    return crux.state(known.lcp, known.inp, known.cls)


def everything(workspace: Workspace, site_id: UUID) -> list[Row]:
    own = google_index.listed(workspace, site_id)
    rows = {
        id_: Row(id_, address, " ".join((title or h1).split()))
        for id_, address, title, h1 in own.values_list("id", "address", "title", "h1")
    }
    known = PageVitals.objects.in_workspace(workspace).filter(page_id__in=own.values("id"))
    for one in known.defer("history", "spread"):
        # What an address the page no longer has was like says nothing of this one.
        if one.page_id in rows and one.address == rows[one.page_id].address:
            rows[one.page_id].known[one.form] = one
    if search_pages._last_day(workspace, site_id) is not None:
        clicks = google_index.clicks_of(workspace, site_id)
        for row in rows.values():
            row.clicks = clicks.get(row.id, 0)
    return list(rows.values())


def narrowed(rows: list[Row], search: str, form: str, state: str) -> list[Row]:
    words = search.casefold().split()
    return [
        row
        for row in rows
        if all(w in row.title.casefold() or w in row.address.casefold() for w in words)
        and (not state or row.state(form) == state)
    ]


def ordered(rows: list[Row], sort: str, form: str, descending: bool) -> list[Row]:
    """Those with nothing to sort by come last either way, and ties always fall the same way."""
    rows = sorted(rows, key=lambda row: (-(row.clicks or 0), row.address))
    have = [row for row in rows if row.value(sort, form) is not None]
    have.sort(key=lambda row: row.value(sort, form), reverse=descending)
    return have + [row for row in rows if row.value(sort, form) is None]


def shares(rows: list[Row]) -> dict[str, dict]:
    """How many pages, and how many of their clicks, stand each way on each kind of device."""
    found = {}
    counted = any(row.clicks is not None for row in rows)
    for form in Form.values:
        pages, clicks = dict.fromkeys(STATES, 0), dict.fromkeys(STATES, 0)
        for row in rows:
            pages[row.state(form)] += 1
            clicks[row.state(form)] += row.clicks or 0
        found[form] = {"pages": pages, "clicks": clicks if counted else None}
    return found


def shown(known: Measured | None, whole: bool = True) -> dict:
    """One address on one kind of device, with its past when `whole`."""
    figures = {m: getattr(known, m) if known else None for m in crux.METRICS}
    found = {
        "state": state_of(known),
        **figures,
        "ratings": {m: crux.rating(m, v) for m, v in figures.items()},
    }
    if not whole:
        return found
    return {
        **found,
        "spread": known.spread if known else {},
        "first_day": known.first_day if known else None,
        "last_day": known.last_day if known else None,
        "measured": known.measured if known else "",
        "checked": known.checked if known else None,
        "error": known.error if known else "",
        "history": known.history if known else [],
    }


def one(workspace: Workspace, site_id: UUID, page_id: UUID) -> dict | None:
    page = google_index.listed(workspace, site_id).filter(id=page_id).first()
    if page is None:
        return None
    rows = PageVitals.objects.in_workspace(workspace).filter(page_id=page_id, address=page.address)
    known = {row.form: row for row in rows}
    clicks = None
    if search_pages._last_day(workspace, site_id) is not None:
        clicks = google_index.clicks_of(workspace, site_id).get(page_id, 0)
    return {
        "id": page.id,
        "address": page.address,
        "title": " ".join((page.title or page.h1).split()),
        "clicks": clicks,
        **{form: shown(known.get(form)) for form in Form.values},
    }


def standing(workspace: Workspace, site: Site) -> dict:
    origin = reading.origin_of(site)
    own = SiteVitals.objects.in_workspace(workspace).filter(site_id=site.id, address=origin)
    known = {row.form: row for row in own}
    rows = everything(workspace, site.id)
    schedule = Schedule.objects.in_workspace(workspace).filter(kind=reading.JOB, subject=site.id).first()
    on = schedule is not None and schedule.on
    check = VitalsCheck.objects.in_workspace(workspace).filter(site_id=site.id).first()
    return {
        "ready": crux.ready(),
        "on": on,
        "reading": reading.is_reading(workspace, site.id),
        "problem": check.problem if check and on else "",
        "pages": len(rows),
        "origin": origin,
        "site": {form: shown(known.get(form)) for form in Form.values},
        "shares": shares(rows),
    }
