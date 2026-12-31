"""What alerts say about the crawlers that read a site. See docs/decisions/0192.

They read the daily totals the Crawlers screen shows, of requests not shown to be someone else's. A
day nothing at all came in for is unknown, and never a day without crawlers.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, timedelta
from uuid import UUID

from django.db import transaction
from django.db.models import F, Q, QuerySet, Sum
from django.db.models.functions import Concat
from django.utils import timezone
from ninja import Field, Schema

from accounts.models import Workspace, hold_workspace
from alerts import runs
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, Point, What

from . import figures, logs, notfound
from .figures import Asked
from .known import Kind, everyone
from .models import CrawledAddress, CrawlerLog, LogBatch

SOURCE = "crawlers"
DAY = timedelta(days=1)
WEEK = 7
CHART_DAYS = 91
# Days are looked at from this hour on, in UTC, so that the last of one has had time to come in.
FROM_HOUR = 2
# How long a crawler can be gone, or errors be up, before that is how things are now.
SETTLED = 28
# Of the days there are, how many of a week it takes to say anything of it.
ENOUGH = 5
AI = (Kind.AI_ANSWERS, Kind.AI_TRAINING)
# Told to go away, rather than that there is nothing there or that the site broke.
REFUSED = (401, 402, 403, 429, 451)
ITEMS = 200


def newest(workspace: Workspace, site_id: UUID) -> date | None:
    """The last day that is surely whole: the one before the last that anything came in for. None with
    no log, or an empty one."""
    log = logs.of_site(workspace, site_id)
    held = figures.days_held(log) if log is not None else []
    if log is None or not held:
        return None
    if logs.is_reading(log):
        raise CannotSay("A log file is still being counted.")
    # A log can say it is already tomorrow.
    day = min(held[-1], timezone.now().astimezone(UTC).date()) - DAY
    if day < held[0]:
        raise CannotSay("There isn't a whole day of the log yet.")
    return day


def look_daily() -> None:
    """Part of the worker's housekeeping: once a day, have each site's log looked at. A log that stopped
    has nothing new to set this off, and that is worth an alert too."""
    now = timezone.now().astimezone(UTC)
    if now.hour < FROM_HOUR:
        return
    due = CrawlerLog.objects.filter(site__isnull=False).filter(Q(looked=None) | Q(looked__lt=now.date()))
    for log_id, workspace_id in list(due.order_by("id").values_list("id", "workspace_id")[:1_000]):
        with transaction.atomic():
            if not hold_workspace(workspace_id, wait=False):
                continue
            mine = CrawlerLog.objects.in_workspace(workspace_id).filter(id=log_id, site__isnull=False)
            mine = mine.filter(Q(looked=None) | Q(looked__lt=now.date()))
            log = mine.select_for_update(skip_locked=True).select_related(None).first()
            if log is None:
                continue
            mine.update(looked=now.date())
            runs.queue(Workspace.objects.get(id=workspace_id), [log.site_id], SOURCE)


# --- what they share ----------------------------------------------------------------------


def _log(look: Look) -> tuple[CrawlerLog, set[date]]:
    log = logs.of_site(look.workspace, look.site.id)
    if log is None or look.day is None:
        raise CannotSay("There is no log.")
    if figures.suspect(log, (look.day - DAY * (WEEK - 1), look.day)):
        # They would all seem to have gone.
        raise CannotSay("Nearly every request fails its check, so the log may have a proxy's addresses.")
    return log, set(figures.days_held(log))


def _span(end: date, days: int) -> list[date]:
    """So many days up to this one, oldest first."""
    return [end - DAY * back for back in range(days - 1, -1, -1)]


def _held(days: list[date], held: set[date]) -> int:
    return sum(day in held for day in days)


def _count(n: int, what: str) -> str:
    return f"{n:,} {what}" if n == 1 else f"{n:,} {what}s"


def _name(crawler: str) -> str:
    known = everyone().get(crawler)
    return known.name if known else crawler


def _on(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def _series(look: Look, held: set[date], by_day: dict[date, int]) -> list[Point]:
    return [Point(d, by_day.get(d, 0) if d in held else None) for d in _span(look.day, CHART_DAYS)]


def _pages(log: CrawlerLog, rows: QuerySet) -> list[Item]:
    """The addresses behind these totals by address, most asked for first."""
    summed = rows.exclude(address__host="").order_by().values("address_id")
    top = list(summed.annotate(n=Sum("requests")).order_by("-n", "address_id")[:ITEMS])
    addresses = CrawledAddress.objects.in_workspace(log.workspace_id).in_bulk([r["address_id"] for r in top])
    own = figures._listed(log, addresses.values())
    found = []
    for row in top:
        address = addresses[row["address_id"]]
        at = f"{address.host}{address.path}"
        page, _title = own.get(at, (None, ""))
        found.append(Item(What.PAGE, f"https://{at}", [Figure("Requests", row["n"])], page=page))
    return found


# --- a crawler that stopped coming --------------------------------------------------------


class Stopped(Schema):
    days: int = Field(default=5, ge=2, le=21, title="Days without it")
    least: int = Field(default=20, ge=1, title="Fewest requests in the 28 days before")


def stopped(look: Look) -> list[Found]:
    """Search and AI crawlers that came on most days, and then didn't."""
    log, held = _log(look)
    rows = figures._site_rows(log, Asked()).filter(day__lte=look.day, day__gt=look.day - DAY * CHART_DAYS)
    by: dict[str, dict[date, int]] = defaultdict(dict)
    for crawler, day, n in rows.order_by().values_list("crawler", "day").annotate(n=Sum("requests")):
        if figures.kind_of(crawler) in (Kind.SEARCH, *AI):
            by[crawler][day] = n
    found = []
    for crawler, days in sorted(by.items()):
        last = max(days)
        since = [day for day in held if last < day <= look.day]
        before = _span(last, SETTLED)
        came, had = sum(day in days for day in before), _held(before, held)
        asked = sum(days.get(day, 0) for day in before)
        # Only days something else came in for show that this one didn't.
        gone = len(since) >= look.settings.days and (look.day - last).days <= SETTLED
        # One that only comes now and then hasn't stopped.
        steady = had >= 2 * WEEK and 2 * came >= had and asked >= look.settings.least
        if not (gone and steady):
            continue
        name, search = _name(crawler), figures.kind_of(crawler) == Kind.SEARCH
        found.append(
            Found(
                subject=crawler,
                title=f"{name} stopped coming",
                severity=LOOK if search else WATCH,
                what=f"It came on {came} of {_count(had, 'day')} up to {_on(last)}, and not once in the "
                f"{len(since)} since that other crawlers came on.",
                figures=[Figure("Requests in the 28 days before", asked)],
                series=_series(look, held, days),
                series_name=f"Requests by {name}",
                notes=[
                    "Look for a new rule in robots.txt, a firewall or a bot setting, if you didn't mean it."
                ],
                began=min(since),
            )
        )
    return found


# --- more errors --------------------------------------------------------------------------


class Errors(Schema):
    percent: float = Field(default=100, gt=0, title="Rose by at least (%)")
    least: int = Field(default=20, ge=1, title="Fewest more errors in 7 days")


ERRORS = {
    "server": ("Crawlers got more server errors", "Pages answered with 500 or over."),
    "missing": (
        "Crawlers found more pages missing",
        "Pages that worked before, or are in your sitemaps, answered with 404 or 410.",
    ),
}


def errors(look: Look) -> list[Found]:
    """The share of requests for pages answered with an error, beside the week before it went up."""
    log, held = _log(look)
    now = _span(look.day, WEEK)
    if _held(now, held) < ENOUGH:
        raise CannotSay("Too many of the last 7 days are missing.")
    first = look.day - DAY * (CHART_DAYS - 1)
    pages = figures._page_rows(log, Asked()).filter(day__range=(first, look.day))
    every = _by_day(pages)
    spelled = pages.annotate(spelled=Concat(F("address__host"), F("address__path")))
    never = notfound.never_there(log, spelled.filter(status__in=notfound.NOT_THERE)).values("address_id")
    kinds = {
        "server": pages.filter(status__gte=500),
        "missing": pages.filter(status__in=notfound.NOT_THERE).exclude(address_id__in=never),
    }
    found = []
    for subject, rows in kinds.items():
        going = look.was(subject)
        # One already found is beside the week before it began, or it would be over once a week had gone by.
        began = going.began if going and going.began else now[0]
        if (look.day - began).days > SETTLED:
            continue
        before = _span(began - DAY, WEEK)
        if _held(before, held) < ENOUGH:
            # Nothing to put it beside.
            if going:
                look.unsure.add(subject)
            continue
        by_day = _by_day(rows)
        bad, was = (sum(by_day.get(d, 0) for d in days) for days in (now, before))
        asked, asked_was = (sum(every.get(d, 0) for d in days) for days in (now, before))
        easier = 0.5 if going else 1
        # As a share, so more crawling isn't taken for more errors. As a number, so one page isn't.
        expected = was * asked / asked_was if asked_was else 0
        more = bad - expected
        if more < look.settings.least * easier or more * 100 < expected * look.settings.percent * easier:
            continue
        title, what = ERRORS[subject]
        found.append(
            Found(
                subject=subject,
                title=title,
                severity=LOOK,
                what=f"{what} The last 7 days beside the 7 before it began.",
                figures=[
                    Figure("Requests answered so", bad, was),
                    Figure("Share of requests", _share(bad, asked), _share(was, asked_was), "%"),
                ],
                items=_pages(log, rows.filter(day__range=(now[0], now[-1]))),
                series=_series(look, held, by_day),
                series_name="Requests answered so",
                began=began,
            )
        )
    return found


def _by_day(rows: QuerySet) -> dict[date, int]:
    return dict(rows.order_by().values_list("day").annotate(n=Sum("requests")))


def _share(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole else None


# --- an AI crawler being turned away ------------------------------------------------------


class Blocked(Schema):
    percent: float = Field(default=50, gt=0, le=100, title="Refused at least (%)")
    least: int = Field(default=10, ge=1, title="Fewest refused in 7 days")


def blocked(look: Look) -> list[Found]:
    """AI crawlers the site refuses. One it stopped by robots.txt never asks, so it can't be seen."""
    log, held = _log(look)
    now = _span(look.day, WEEK)
    if _held(now, held) < ENOUGH:
        raise CannotSay("Too many of the last 7 days are missing.")
    pages = figures._page_rows(log, Asked(kind="ai")).filter(
        day__range=(look.day - DAY * (CHART_DAYS - 1), look.day)
    )
    week = pages.filter(day__gte=now[0]).order_by().values_list("crawler")
    said = week.annotate(all=Sum("requests"), no=Sum("requests", filter=Q(status__in=REFUSED), default=0))
    counts = {crawler: (every, no) for crawler, every, no in said}
    found = []
    for crawler in sorted({*counts, *look.going}):
        every, no = counts.get(crawler, (0, 0))
        going = look.was(crawler)
        easier = 0.5 if going else 1
        if going and every < look.settings.least * easier and _came_lately(pages, crawler, look.day):
            # It hardly came, which doesn't show it would be let in.
            look.unsure.add(crawler)
            continue
        if no < look.settings.least * easier or no * 100 < every * look.settings.percent * easier:
            continue
        refused = pages.filter(crawler=crawler, status__in=REFUSED)
        by_day = _by_day(refused)
        name = _name(crawler)
        codes = refused.filter(day__gte=now[0]).order_by().values_list("status").annotate(n=Sum("requests"))
        answered = " and ".join(str(code) for code, _n in sorted(codes, key=lambda c: (-c[1], c[0]))[:2])
        found.append(
            Found(
                subject=crawler,
                title=f"{name} is being turned away",
                severity=LOOK if figures.kind_of(crawler) == Kind.AI_ANSWERS else WATCH,
                what=f"{no:,} of its {_count(every, 'request')} for pages in the last 7 days were refused, "
                f"with {answered}.",
                figures=[
                    Figure("Refused", no),
                    Figure("Share of its requests", _share(no, every), None, "%"),
                ],
                items=_pages(log, refused.filter(day__gte=now[0])),
                series=_series(look, held, by_day),
                series_name=f"{name} refused",
                notes=[
                    "If you mean to block it, dismiss this. If not, look at your firewall and bot settings."
                ],
                began=going.began if going and going.began else min(d for d in by_day if d >= now[0]),
            )
        )
    return found


def _came_lately(pages: QuerySet, crawler: str, day: date) -> bool:
    return pages.filter(crawler=crawler, day__gt=day - DAY * SETTLED).exists()


# --- the log itself -----------------------------------------------------------------------


class Silent(Schema):
    days: int = Field(default=3, ge=1, le=28, title="Days without anything")


def silent(look: Look) -> list[Found]:
    """A log that was sent day after day, and then wasn't. Nothing else here would say so, as they all
    wait for a new day."""
    log = logs.of_site(look.workspace, look.site.id)
    # Files added by hand stop when someone stops adding them.
    if log is None or not log.token_hash or log.received_at is None or log.kept_at is None:
        return []
    if LogBatch.objects.in_workspace(look.workspace).filter(log=log).exists():
        raise CannotSay("Some requests are still waiting to be counted.")
    held = set(figures.days_held(log))
    today = timezone.now().astimezone(UTC).date()
    past = [day for day in held if day <= today]
    if not past:
        return []
    last = max(past)
    quiet = (today - last).days - 1
    # A site that few crawlers read has days without any.
    if quiet < look.settings.days or _held(_span(last, WEEK), held) < ENOUGH:
        return []
    still = timezone.now() - log.received_at < DAY * look.settings.days
    return [
        Found(
            title="Crawlers' requests stopped coming in",
            severity=LOOK,
            what=(
                f"Requests still arrive, and none since {_on(last)} was from a crawler."
                if still
                else f"Nothing has been sent since {_on(log.received_at.astimezone(UTC).date())}."
            )
            + " Until they do, nothing here can say what crawlers do.",
            notes=["Look at the Worker, plugin or script that sends them."],
            began=last + DAY,
        )
    ]
