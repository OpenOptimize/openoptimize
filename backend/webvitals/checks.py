"""What alerts say about a site's Core Web Vitals. See docs/decisions/0201.

Google gives each week's figures for 28 days, so a week is compared with the last one that passed.
An address without figures says nothing, and is never taken for a slow one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from django.db.models import Max
from ninja import Field, Schema

from accounts.models import Workspace
from alerts import registry
from alerts.groups import grouped
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, Point, What
from googleindex import checking as google_index

from . import crux, listing, reading
from .models import Form, Measured, PageVitals, SiteVitals

# How long it can stay as it is before that is how things are now.
SETTLED = timedelta(days=56)
# A smaller move in Cumulative Layout Shift than this is nothing, however big a part of it that is.
CLS_LEAST = 0.02
NAMES, UNITS = {"lcp": "LCP", "inp": "INP", "cls": "CLS"}, {"lcp": " (ms)", "inp": " (ms)", "cls": ""}
ON = {Form.PHONE: "phones", Form.DESKTOP: "computers"}
PASSING = "LCP passes up to 2,500 ms, INP up to 200 ms and CLS up to 0.1."
LATE = "Each week's data is for the 28 days up to it, so a change shows slowly, and so does a fix."


@dataclass(frozen=True)
class _Fell:
    """One address on one kind of device that passed, and no longer does."""

    # The first week it didn't pass.
    began: date
    before: dict
    now: dict
    # The figure that got the worst.
    metric: str


def newest(workspace: Workspace, site_id: UUID) -> date | None:
    """The last day of the newest week Google gave for the site or any page. The day Google was asked,
    when it has figures for none of it now. None while checking is off."""
    if not reading.is_on(workspace, site_id):
        return None
    pages = google_index.listed(workspace, site_id).values("id")
    told = [
        rows.aggregate(week=Max("last_day"), asked=Max("checked"))
        for rows in (
            SiteVitals.objects.in_workspace(workspace).filter(site_id=site_id),
            PageVitals.objects.in_workspace(workspace).filter(page_id__in=pages),
        )
    ]
    asked = [t["asked"].date() for t in told if t["asked"]]
    if not asked:
        raise CannotSay("Google hasn't answered yet.")
    return max((t["week"] for t in told if t["week"]), default=max(asked))


def _fell(known: Measured | None, look: Look, percent: float, going: bool) -> _Fell | None:
    """How it stopped passing. One found before goes on until it passes again, even when Google has no
    figures for it for a while. A new one has to have got worse by `percent`."""
    # A week Google gave too little for says nothing either way.
    weeks = [w for w in known.history if _state(w) in ("passes", "fails")] if known is not None else []
    if not weeks or _state(weeks[-1]) == "passes":
        return None
    if not going and str(known.last_day) != weeks[-1]["day"]:
        return None
    passed = next((n for n in reversed(range(len(weeks))) if _state(weeks[n]) == "passes"), None)
    if passed is None:
        return None
    before, now = weeks[passed], weeks[-1]
    began = date.fromisoformat(weeks[passed + 1]["day"])
    if look.day - began >= SETTLED:
        return None
    failing = [m for m in crux.METRICS if crux.rating(m, now[m]) not in ("", "good")]
    # By how much of what it was, or nothing where that isn't known.
    worse = {
        m: 0.0 if before[m] is None else (now[m] - before[m]) / max(before[m], crux.LIMITS[m][0] / 10)
        for m in failing
    }
    if "cls" in worse and now["cls"] - (before["cls"] or 0) < CLS_LEAST:
        worse["cls"] = 0.0
    metric = max(failing, key=lambda m: worse[m])
    return None if worse[metric] * 100 < percent and not going else _Fell(began, before, now, metric)


def _state(week: dict) -> str:
    return crux.state(week["lcp"], week["inp"], week["cls"])


def _figures(fell: _Fell, on: str = "") -> list[Figure]:
    """The figures that keep it from passing, the worst first."""
    failing = [m for m in crux.METRICS if crux.rating(m, fell.now[m]) not in ("", "good")]
    failing.sort(key=lambda m: m != fell.metric)
    # Each on its own, as a figure given with the one before is taken to be better when it is higher.
    return [
        Figure(f"{NAMES[m]}{on}{when}{UNITS[m]}", week[m])
        for m in failing
        for when, week in (("", fell.now), (" before", fell.before))
        if week[m] is not None
    ]


def _change(fell: _Fell) -> str:
    before, now, unit = fell.before[fell.metric], fell.now[fell.metric], UNITS[fell.metric].strip(" ()")
    said = [
        f"{value:,.2f}" if fell.metric == "cls" else f"{value:,.0f} {unit}"
        for value in (before, now)
        if value is not None
    ]
    if before is None:
        return f"{NAMES[fell.metric]} is {said[0]}."
    return f"{NAMES[fell.metric]} went from {said[0]} to {said[1]}."


# --- the whole site -----------------------------------------------------------------------


class Worse(Schema):
    percent: float = Field(default=10, ge=1, le=100, title="Worse by at least (%)")


def site_worse(look: Look) -> list[Found]:
    origin = reading.origin_of(look.site)
    rows = SiteVitals.objects.in_workspace(look.workspace).filter(site=look.site, address=origin)
    found = []
    for row in rows.order_by("form"):
        fell = _fell(row, look, look.settings.percent, look.was(row.form) is not None)
        if fell is None:
            continue
        found.append(
            Found(
                subject=row.form,
                title=f"Core Web Vitals no longer pass on {ON[row.form]}",
                severity=LOOK,
                what=f"All of {origin} passed before. {_change(fell)}",
                figures=_figures(fell),
                series=[Point(date.fromisoformat(w["day"]), w[fell.metric]) for w in row.history],
                series_name=NAMES[fell.metric] + UNITS[fell.metric],
                notes=[PASSING, LATE],
                began=fell.began,
            )
        )
    return found


# --- pages --------------------------------------------------------------------------------


class PagesWorse(Worse):
    clicks: int = Field(default=10, ge=0, title="Minimum clicks in 28 days")


def pages_worse(look: Look) -> list[Found]:
    members = {key for alert in look.going.values() for key in alert.members}
    rows = {row.id: row for row in listing.everything(look.workspace, look.site.id)}
    known = PageVitals.objects.in_workspace(look.workspace).filter(page_id__in=rows).defer("spread")
    fallen: dict[str, tuple[listing.Row, str, _Fell]] = {}
    for one in known.iterator():
        row, key = rows[one.page_id], f"{one.page_id} {one.form}"
        going = key in members
        # Without Search Console figures nobody knows how many it has.
        few = row.clicks is not None and row.clicks < look.settings.clicks
        if one.address != row.address or (few and not going):
            continue
        fell = _fell(one, look, look.settings.percent, going)
        if fell is not None:
            fallen[key] = (row, one.form, fell)
    found = []
    for subject, keys in grouped(look, fallen).items():
        those = sorted((fallen[k] for k in keys), key=lambda f: (-(f[0].clicks or 0), f[0].address, f[1]))
        items: dict[UUID, Item] = {}
        clicks = {}
        for row, form, fell in those:
            item = items.setdefault(row.id, Item(What.PAGE, row.address, page=row.id))
            item.figures.extend(_figures(fell, f" on {ON[form]}"))
            if row.clicks is not None:
                clicks[row.id] = row.clicks
        n = len(items)
        figures = [Figure("Pages", n)]
        if clicks:
            figures.append(Figure("Clicks in the last 28 days", sum(clicks.values())))
        found.append(
            Found(
                subject=subject,
                title=f"{'1 page' if n == 1 else f'{n:,} pages'} no longer {'passes' if n == 1 else 'pass'} "
                "Core Web Vitals",
                severity=WATCH,
                what="These pages passed before. They’re now slower or less stable for visitors.",
                figures=figures,
                items=list(items.values()),
                members=keys,
                notes=[PASSING, LATE, "Pages Google has too few visits for are left out."],
                began=min(fell.began for _, _, fell in those),
            )
        )
    return found


def add() -> None:
    registry.source(reading.ALERTS, "Core Web Vitals", newest)
    registry.register(
        "web-vitals.site-worse",
        "Core Web Vitals got worse",
        Worse,
        site_worse,
        source=reading.ALERTS,
        about="The whole site passed on mobile or desktop, and no longer does. "
        "The alert clears when the site "
        "passes again, or after eight weeks.",
    )
    registry.register(
        "web-vitals.pages-worse",
        "Pages got slower",
        PagesWorse,
        pages_worse,
        source=reading.ALERTS,
        about="Pages that passed Core Web Vitals and no longer do.",
    )
