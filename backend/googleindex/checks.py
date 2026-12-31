"""What alerts say about how a site's pages stand in Google's index. See docs/decisions/0201.

They read what Google last said of each page, as the Indexing screen does (`listing`). A page
nobody has an answer for is unknown, and never "not indexed".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from uuid import UUID

from django.db.models import Max
from django.utils import timezone
from ninja import Field, Schema

from accounts.models import Workspace
from alerts import registry, runs
from alerts.groups import grouped
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, Point, What
from briefs import jobs
from briefs.models import Job
from googledata.properties import GOOGLE_ZONE, of_site

from . import checking, listing
from .models import IndexDay

SOURCE = "indexing"
CHART_DAYS = 91
# How long a page can stay out before that is how things are now.
SETTLED = timedelta(days=56)
# The share of a site's pages Google has to have answered for before the rest are spoken of.
KNOWN = 80
# How far over its limit the share has to be before it is over, so it doesn't come and go.
CLEAR = 2
REASONS_NAMED = 3


def newest(workspace: Workspace, site_id: UUID) -> date | None:
    """The last day any page was checked. None while checking is off or has nothing to ask through, as
    nothing would say that an alert is over."""
    if not checking.is_on(workspace, site_id) or not of_site(workspace, site_id):
        return None
    days = IndexDay.objects.in_workspace(workspace).filter(site_id=site_id)
    day = days.aggregate(day=Max("day"))["day"]
    if day is None:
        raise CannotSay("Google hasn't answered for any page yet.")
    return day


def look_again(job: Job, site_id: UUID) -> None:
    """Have the checks answer with what a job that asked Google found. More is found later on the same
    day, so they answer anew for it."""
    with jobs.leased(job):
        runs.queue(job.workspace, [site_id], SOURCE, anew=True)


# --- pages --------------------------------------------------------------------------------


def _count(number: int) -> str:
    return "1 page" if number == 1 else f"{number:,} pages"


def _item(row: listing.Row) -> Item:
    clicks = [] if row.clicks is None else [Figure("Clicks", row.clicks)]
    return Item(What.PAGE, row.address, clicks, page=row.id)


def _reasons(rows: list[listing.Row]) -> str:
    """Google's own words for why, the most common first."""
    counts = Counter(row.reason for row in rows if row.reason)
    said = sorted(counts.items(), key=lambda r: (-r[1], r[0]))
    named = "; ".join(f"{reason} ({_count(n)})" for reason, n in said[:REASONS_NAMED])
    more = len(said) - REASONS_NAMED
    return f"Google says: {named}" + (f"; and {more} more." if more > 0 else ".") if named else ""


def _groups(
    look: Look,
    wrong: Callable[[listing.Row], bool],
    began: Callable[[listing.Row], datetime],
    lasts: Callable[[listing.Row, date | None], bool],
    say: Callable[[int], tuple[str, str]],
    least: int,
    notes: list[str],
) -> list[Found]:
    """One alert for the pages that began in the same week, those with the most clicks first."""
    since = {key: alert.began for alert in look.going.values() for key in alert.members}

    def unsaid(row: listing.Row) -> bool:
        """Google last said nothing clear of it, so it is still as it was, for as long as that can last."""
        asked = row.known is not None and row.known.checked is not None
        return asked and row.status == "unknown" and str(row.id) in since and lasts(row, since[str(row.id)])

    rows = {
        str(row.id): row
        for row in listing.everything(look.workspace, look.site.id)
        if wrong(row) or unsaid(row)
    }
    found = []
    for subject, keys in grouped(look, rows).items():
        if look.was(subject) is None and len(keys) < least:
            continue
        those = sorted((rows[k] for k in keys), key=lambda r: (-(r.clicks or 0), r.address))
        title, what = say(len(those))
        clicks = [r.clicks for r in those if r.clicks is not None]
        figures = [Figure("Pages", len(those))]
        if clicks:
            figures.append(Figure("Clicks in the last 28 days", sum(clicks)))
        found.append(
            Found(
                subject=subject,
                title=title,
                what=what,
                # Without figures nobody knows that they had none.
                severity=LOOK if not clicks or sum(clicks) else WATCH,
                figures=figures,
                items=[_item(row) for row in those],
                members=[str(row.id) for row in those],
                notes=[note for note in [_reasons(those), *notes] if note],
                began=min(began(row) for row in those).astimezone(GOOGLE_ZONE).date(),
            )
        )
    return found


class Dropped(Schema):
    pages: int = Field(default=1, ge=1, title="Fewest pages")


def dropped(look: Look) -> list[Found]:
    now = timezone.now()

    def say(n: int) -> tuple[str, str]:
        them = "It was" if n == 1 else "They were"
        return (
            f"{_count(n)} dropped out of Google",
            f"{them} in Google's index before, and can't be found now.",
        )

    return _groups(
        look,
        lambda row: "dropped" in row.needs and row.dropped is not None and now - row.dropped < SETTLED,
        lambda row: row.dropped or now,
        lambda row, since: since is not None and look.day - since < SETTLED,
        say,
        look.settings.pages,
        ["The day is when we noticed. It can have happened since the check before."],
    )


class NewOut(Schema):
    days: int = Field(default=14, ge=7, le=60, title="Days a new page is given")
    pages: int = Field(default=1, ge=1, title="Fewest pages")


def new_out(look: Look) -> list[Found]:
    now, given = timezone.now(), timedelta(days=look.settings.days)

    def wrong(row: listing.Row) -> bool:
        return (
            row.status == "not-indexed"
            and row.joined
            and row.dropped is None
            and given <= now - row.first_seen < listing.NEW_UNTIL
        )

    def say(n: int) -> tuple[str, str]:
        it, was = ("it", "was") if n == 1 else ("they", "were")
        return (
            f"{_count(n).replace('page', 'new page')} not in Google",
            f"Google hasn't indexed {'it' if n == 1 else 'them'}, {look.settings.days} days or more after "
            f"{it} {was} found.",
        )

    return _groups(
        look,
        wrong,
        lambda row: row.first_seen + given,
        lambda row, since: now - row.first_seen < listing.NEW_UNTIL,
        say,
        look.settings.pages,
        ["Pages found on the day the site was added are left out, as they may be old."],
    )


# --- the whole site -----------------------------------------------------------------------


class Coverage(Schema):
    percent: float = Field(default=50, ge=1, le=100, title="Fewest pages indexed (%)")
    pages: int = Field(default=20, ge=1, title="Fewest pages checked")


def _share(day: IndexDay) -> float | None:
    """The part of the pages Google answered for that is indexed. None when that is too few to go by."""
    if not day.checked or day.checked * 100 < day.pages * KNOWN:
        return None
    return day.indexed * 100 / day.checked


def coverage(look: Look) -> list[Found]:
    days = IndexDay.objects.in_workspace(look.workspace).filter(
        site=look.site, day__gt=look.day - timedelta(days=CHART_DAYS), day__lte=look.day
    )
    by_day = {row.day: row for row in days}
    last = by_day[look.day]
    limits = look.settings
    if last.pages < limits.pages:
        return []
    now = _share(last)
    if last.checked < limits.pages:
        raise CannotSay(f"Google has answered for fewer than {limits.pages:,} pages.")
    if now is None:
        raise CannotSay(f"Google has answered for fewer than {KNOWN}% of the pages.")
    under = min(limits.percent + CLEAR, 100) if look.was("") else limits.percent
    if now >= under:
        return []
    shares = {day: _share(row) for day, row in by_day.items()}
    began = look.day
    for day in sorted(shares, reverse=True):
        share = shares[day]
        if share is not None and share >= limits.percent:
            break
        began = day if share is not None else began
    rows = listing.everything(look.workspace, look.site.id)
    out = listing.ordered([row for row in rows if row.status == "not-indexed"], "clicks", True)
    chart = [look.day - timedelta(days=n) for n in reversed(range(CHART_DAYS))]
    return [
        Found(
            title=f"Only {_percent(now)} of pages are in Google",
            severity=LOOK,
            what=f"Google answered for {_count(last.checked)} and has {last.indexed:,} of them. "
            f"Your limit is {limits.percent:g}%.",
            figures=[
                Figure("Indexed", round(now, 1), unit="%"),
                Figure("Not indexed", last.checked - last.indexed),
            ],
            items=[_item(row) for row in out[: runs.ITEMS_KEPT]],
            series=[Point(day, _rounded(shares.get(day))) for day in chart],
            series_name="Pages indexed",
            series_unit="%",
            notes=[
                note
                for note in [
                    _reasons(out),
                    _left_out(last.pages - last.checked),
                    f"It is over at {min(limits.percent + CLEAR, 100):g}%.",
                    "Some pages are meant to be left out, such as those that lead to another. "
                    "Set the limit to suit.",
                ]
                if note
            ],
            began=began,
        )
    ]


def _percent(share: float) -> str:
    # Never the limit itself when it is under it.
    return f"{int(share)}%" if share >= 1 else "under 1%"


def _rounded(share: float | None) -> float | None:
    return None if share is None else round(share, 1)


def _left_out(unknown: int) -> str:
    if not unknown:
        return ""
    have, are = ("has", "is") if unknown == 1 else ("have", "are")
    return f"{_count(unknown)} {have} no answer yet, and {are} left out."


def add() -> None:
    registry.source(SOURCE, "Indexing", newest)
    registry.register(
        "indexing.dropped",
        "Pages dropped out of Google",
        Dropped,
        dropped,
        source=SOURCE,
        about="Pages Google had in its index and no longer has. One is over when it is back, or after "
        "eight weeks.",
    )
    registry.register(
        "indexing.new-out",
        "New pages not in Google",
        NewOut,
        new_out,
        source=SOURCE,
        about="Pages found on the site since it was added that Google still hasn't indexed, until they are "
        "90 days old.",
    )
    registry.register(
        "indexing.coverage",
        "Too few pages in Google",
        Coverage,
        coverage,
        source=SOURCE,
        about="The part of the pages Google answered for that is in its index, against your limit.",
    )
