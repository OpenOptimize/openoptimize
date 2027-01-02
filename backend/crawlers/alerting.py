"""What alerts say about the crawlers that read a site. See docs/decisions/0192.

They read the daily totals the Crawlers screen shows, of requests not shown to be someone else's. A
day nothing at all came in for is unknown, and never a day without crawlers.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet, Sum
from django.db.models.functions import Concat
from django.utils import timezone
from ninja import Field, Schema

from accounts.models import Workspace, hold_workspace
from alerts import runs
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, Point, What

from . import figures, logs, notfound
from .figures import Asked
from .known import Kind, everyone
from .models import Check, CrawledAddress, CrawlerLog, LogBatch, LogDay

SOURCE = "crawlers"
DAY = timedelta(days=1)
WEEK = 7
CHART_DAYS = 91
# Days are looked at from this hour on, in UTC, so that the last of one has had time to come in.
FROM_HOUR = 2
# A log older than this, such as last year's added by hand, says nothing of how things are now.
STALE = 14
# The longest to wait for something that has skipped days before, so one long gap doesn't hide the next.
PATIENCE_MAX = 14
# How long a crawler can be gone, or errors be up, before that is how things are now.
SETTLED = 28
# Of the days there are, how many of a week it takes to say anything of it.
ENOUGH = 5
AI = (Kind.AI_ANSWERS, Kind.AI_TRAINING)
# Told to go away, rather than that there is nothing there or that the site broke.
REFUSED = (401, 402, 403, 429, 451)
ITEMS = 200
# Too small a share of requests to say anything of, however many more it is than before.
SHARE_LEAST = 0.001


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
    if day < timezone.now().astimezone(UTC).date() - DAY * STALE:
        raise CannotSay(
            f"The last whole day of the log is {_on(day)}, too long ago to say how things are now."
        )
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
        raise CannotSay("No log data yet. Add it on the Crawlers screen.")
    if figures.suspect(log, (look.day - DAY * (WEEK - 1), look.day)):
        # They would all seem to have gone.
        raise CannotSay("Nearly every request fails its check, so the log may have a proxy's IP addresses.")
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


def _longest_gap(came: set[date], days: list[date]) -> int:
    """The most of these days in a row it didn't come on, between two it did."""
    longest = gap = 0
    seen = False
    for day in days:
        if day not in came:
            gap += 1
            continue
        longest = max(longest, gap) if seen else longest
        seen, gap = True, 0
    return longest


def _patience(days: int, came: set[date], before: list[date]) -> int:
    """How many days without it to wait for: longer for one that skips days, by the most it has skipped."""
    return max(days, min(PATIENCE_MAX, 2 * _longest_gap(came, before) + 1))


def _pages(log: CrawlerLog, rows: QuerySet) -> list[Item]:
    """The addresses behind these totals by address, most asked for first."""
    rows = rows.exclude(address__host="").order_by()
    top = list(rows.values("address_id").annotate(n=Sum("requests")).order_by("-n", "address_id")[:ITEMS])
    addresses = CrawledAddress.objects.in_workspace(log.workspace_id).in_bulk([r["address_id"] for r in top])
    own = figures._listed(log, addresses.values())
    found = []
    for row in top:
        address = addresses[row["address_id"]]
        at = f"{address.host}{address.path}"
        page, _title = own.get(at, (None, ""))
        found.append(Item(What.PAGE, f"https://{at}", [Figure("Requests", row["n"])], page=page))
    if len(found) == ITEMS:
        # No more than those are kept, but how many there were is, and that is read from the length.
        total = rows.aggregate(n=Count("address_id", distinct=True))["n"]
        found += [Item(What.PAGE, "")] * (total - ITEMS)
    return found


# --- a crawler that stopped coming --------------------------------------------------------


class Stopped(Schema):
    days: int = Field(default=5, ge=2, le=21, title="Days without a visit")
    least: int = Field(default=20, ge=1, title="Minimum requests in the 28 days before")


def stopped(look: Look) -> list[Found]:
    """Search and AI crawlers that came on most days, and then didn't."""
    log, held = _log(look)
    rows = figures._site_rows(log, Asked(check="all")).filter(day__gt=look.day - DAY * CHART_DAYS)
    by: dict[str, dict[date, int]] = defaultdict(dict)
    fakes: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    summed = (
        rows.order_by()
        .values_list("crawler", "day")
        .annotate(
            n=Sum("requests", filter=~Q(check_state=Check.FAILED), default=0),
            no=Sum("requests", filter=Q(check_state=Check.FAILED), default=0),
        )
    )
    for crawler, day, n, no in summed:
        if figures.kind_of(crawler) in (Kind.SEARCH, *AI):
            if n:
                by[crawler][day] = n
            fakes[crawler][day] += no
    found = []
    for crawler, days in sorted(by.items()):
        # One that came today is back, though today isn't over.
        last = max(days)
        since = sorted(day for day in held if last < day <= look.day)
        before = [day for day in _span(last, SETTLED) if day in held]
        came = sum(day in days for day in before)
        asked = sum(days.get(day, 0) for day in before)
        # Only days something else came in for show that this one didn't.
        patience = _patience(look.settings.days, set(days), before)
        gone = len(since) >= patience and (look.day - last).days <= SETTLED
        # One that only comes now and then hasn't stopped.
        steady = len(before) >= 2 * WEEK and 2 * came >= len(before) and asked >= look.settings.least
        if not (gone and steady):
            continue
        no, no_before = (sum(fakes[crawler].get(d, 0) for d in days_) for days_ in (since, before))
        if 2 * (no / len(since) - no_before / len(before)) >= asked / len(before):
            # As many more now fail their check as used to pass it: it may well still come, from an
            # address its maker hasn't listed or through a proxy.
            if look.was(crawler):
                look.unsure.add(crawler)
            continue
        name, search = _name(crawler), figures.kind_of(crawler) == Kind.SEARCH
        files = figures._page_rows(log, Asked(crawler=crawler, files=True)).filter(day__in=since)
        robots = files.filter(address__path="/robots.txt").exists()
        found.append(
            Found(
                subject=crawler,
                title=f"{name} stopped crawling",
                severity=LOOK if search else WATCH,
                what=f"It asked for pages on {came} of {_count(len(before), 'day')} up to {_on(last)}, and "
                f"on none of the {len(since)} since that other crawlers came on.",
                figures=[Figure("Requests in the 28 days before", asked)],
                series=_series(look, held, days),
                series_name=f"Requests by {name}",
                notes=[
                    "It still reads your robots.txt, so look there first for a rule that keeps it out."
                    if robots
                    else "Look for a new rule in robots.txt, a firewall or a bot setting, if you didn't "
                    "mean it."
                ],
                began=since[0],
            )
        )
    return found


# --- more errors --------------------------------------------------------------------------


class Errors(Schema):
    percent: float = Field(default=100, gt=0, title="Rose by at least (%)")
    least: int = Field(default=20, ge=1, title="Minimum extra errors in 7 days")


ERRORS = {
    "server": ("More server errors for crawlers", "Pages answered with 500 or over."),
    "missing": (
        "More 404s for crawlers",
        "Pages that worked before, or are in your sitemaps, answered with 404 or 410.",
    ),
}


@dataclass(frozen=True)
class _Rise:
    """A rise in errors that is still going on."""

    # The week from before it, which it stays beside.
    before: list[date]
    began: date
    # The one it came on top of.
    under: _Rise | None = None


@dataclass(frozen=True)
class _Counts:
    bad: dict[date, int]
    every: dict[date, int]

    def of(self, days: list[date]) -> tuple[int, int]:
        return sum(self.bad.get(d, 0) for d in days), sum(self.every.get(d, 0) for d in days)


def errors(look: Look) -> list[Found]:
    """The share of requests for pages answered with an error, beside the week before it went up."""
    log, held = _log(look)
    now = _span(look.day, WEEK)
    if _held(now, held) < ENOUGH:
        raise CannotSay("Too many of the last 7 days are missing.")
    with transaction.atomic(), connection.cursor() as cursor:
        # Side by side, Postgres shares what it reads through memory a container has little of, and
        # fails when a big log fills it.
        cursor.execute("SET LOCAL max_parallel_workers_per_gather = 0")
        return _errors(look, log, held, now)


def _errors(look: Look, log: CrawlerLog, held: set[date], now: list[date]) -> list[Found]:
    first = look.day - DAY * (CHART_DAYS - 1)
    pages = figures._page_rows(log, Asked()).filter(day__range=(first, look.day))
    every = _by_day(pages)
    # Not those of addresses past the most that are kept apart: they share one row, and nothing says which
    # of them ever worked.
    missing = pages.filter(status__in=notfound.NOT_THERE).exclude(address__host="")
    spelled = missing.annotate(spelled=Concat(F("address__host"), F("address__path")))
    never = notfound.never_there(log, spelled, worked=notfound.GIVEN)
    kinds = {
        "server": pages.filter(status__gte=500),
        "missing": missing.filter(~Exists(never.filter(address_id=OuterRef("address_id")))),
    }
    found = []
    for subject, rows in kinds.items():
        counts = _Counts(_by_day(rows), every)
        rise, unsure = _rise(look, held, counts)
        if unsure:
            look.unsure.add(subject)
        if rise is None:
            continue
        (bad, asked), (was, asked_was) = counts.of(now), counts.of(rise.before)
        title, what = ERRORS[subject]
        found.append(
            Found(
                subject=subject,
                title=title,
                severity=LOOK,
                what=f"{what} The 7 days up to {_on(look.day)} beside the 7 up to "
                f"{_on(rise.before[-1])}, before it rose.",
                figures=[
                    Figure("Requests answered so", bad, was),
                    Figure("Share of requests", _share(bad, asked), _share(was, asked_was), "%"),
                ],
                items=_pages(log, rows.filter(day__range=(now[0], now[-1]))),
                series=_series(look, held, counts.bad),
                series_name="Requests answered so",
                began=rise.began,
            )
        )
    return found


def _rise(look: Look, held: set[date], counts: _Counts) -> tuple[_Rise | None, bool]:
    """The rise there is on the last day, and whether there is one nothing can be said of. Every day is
    gone through in turn, as the alert kept from last time can be of an earlier rise."""
    rise: _Rise | None = None
    unsure = False

    def rose(now: list[date], before: list[date], *, going: bool) -> bool:
        return _rose(look.settings, *counts.of(now), *counts.of(before), going=going)

    for day in _span(look.day, CHART_DAYS)[2 * WEEK - 1 :]:
        now = _span(day, WEEK)
        unsure = False
        if _held(now, held) < ENOUGH:
            continue
        just = _span(now[0] - DAY, WEEK)
        known = _held(just, held) >= ENOUGH and counts.of(just)[1] > 0
        # A level that had settled can rise again, and that one's days are its own.
        again = rise is not None and just[0] >= rise.began and known and rose(now, just, going=False)
        if rise and not again:
            # When the newer one is over, the one under it may not be.
            while rise and ((day - rise.began).days > SETTLED or not rose(now, rise.before, going=True)):
                rise = rise.under
            continue
        bad, asked = counts.of(now)
        if not known:
            # Nothing to put it beside, which matters only if there are errors.
            unsure = bad >= look.settings.least
        elif again or rose(now, just, going=False):
            # The first day nearer to what it is now than to what it was.
            was, asked_was = counts.of(just)
            middle = (bad / asked + was / asked_was) / 2
            daily = ((d, *counts.of([d])) for d in now)
            began = next(d for d, no, all_ in daily if all_ and no / all_ >= middle)
            rise = _Rise(just, began, rise)
    return rise, unsure


def _rose(limits: Errors, bad: int, asked: int, was: int, asked_was: int, *, going: bool) -> bool:
    easier = 0.5 if going else 1
    # As a share, so more crawling isn't taken for more errors. As a number, so one page isn't.
    more = bad - was * asked / asked_was if asked else 0
    if more <= 0 or more < limits.least * easier or bad < asked * SHARE_LEAST * easier:
        return False
    times = 1 + limits.percent * easier / 100
    # Or as much less went well: a share over half can't double.
    return (
        bad * asked_was >= was * asked * times
        or (asked - bad) * asked_was * times <= (asked_was - was) * asked
    )


def _by_day(rows: QuerySet) -> dict[date, int]:
    return dict(rows.order_by().values_list("day").annotate(n=Sum("requests")))


def _share(part: int, whole: int) -> float | None:
    share = 100 * part / whole if whole else None
    return share if share is None else round(share, 1 if share >= 1 else 3)


# --- an AI crawler being turned away ------------------------------------------------------


class Blocked(Schema):
    percent: float = Field(default=50, gt=0, le=100, title="Refused at least (%)")
    least: int = Field(default=10, ge=1, title="Minimum blocked requests in 7 days")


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
        few = every < look.settings.least * easier
        mostly = no * 100 >= every * look.settings.percent * easier
        if going and few and mostly and _came_lately(pages, crawler, look.day):
            # It hardly came and was mostly still refused, which doesn't show it would be let in.
            look.unsure.add(crawler)
            continue
        if no < look.settings.least * easier or not mostly:
            continue
        refused = pages.filter(crawler=crawler, status__in=REFUSED)
        by_day = _by_day(refused)
        name = _name(crawler)
        notes = ["If you mean to block it, dismiss this. If not, look at your firewall and bot settings."]
        if refused.filter(day__gte=now[0], check_state=Check.NONE).exists():
            notes.append(f"Some of these couldn't be checked, so they may be from someone posing as {name}.")
        codes = refused.filter(day__gte=now[0]).order_by().values_list("status").annotate(n=Sum("requests"))
        answered = " and ".join(str(code) for code, _n in sorted(codes, key=lambda c: (-c[1], c[0]))[:2])
        found.append(
            Found(
                subject=crawler,
                title=f"{name} is being blocked",
                severity=LOOK if figures.kind_of(crawler) == Kind.AI_ANSWERS else WATCH,
                what=f"{no:,} of its {_count(every, 'request')} for pages in the 7 days up to "
                f"{_on(look.day)} were refused, with {answered}.",
                figures=[
                    Figure("Refused", no),
                    Figure("Share of its requests", _share(no, every), None, "%"),
                ],
                items=_pages(log, refused.filter(day__gte=now[0])),
                series=_series(look, held, by_day),
                series_name=f"{name} refused",
                notes=notes,
                began=_refused_since(
                    now[0], by_day, _by_day(pages.filter(crawler=crawler)), look.settings.percent * easier
                ),
            )
        )
    return found


def _refused_since(week: date, no: dict[date, int], every: dict[date, int], percent: float) -> date:
    """The first of the days it was mostly refused on, up to the last, passing over those it didn't come."""
    began = None
    for day in sorted(every, reverse=True):
        if no.get(day, 0) * 100 >= every[day] * percent:
            began = day
        elif began and day < week:
            break
    return began or min(d for d in no if d >= week)


def _came_lately(pages: QuerySet, crawler: str, day: date) -> bool:
    return pages.filter(crawler=crawler, day__gt=day - DAY * SETTLED).exists()


# --- the log itself -----------------------------------------------------------------------


class Silent(Schema):
    days: int = Field(default=3, ge=1, le=28, title="Days without log data")


def silent(look: Look) -> list[Found]:
    """A log that was sent day after day, and then wasn't. Nothing else here would say so, as they all
    wait for a new day."""
    log = logs.of_site(look.workspace, look.site.id)
    if log is None or not log.token_hash or log.received_at is None:
        return []
    today = timezone.now().astimezone(UTC).date()
    # Files added by hand stop when someone stops adding them.
    days = LogDay.objects.in_workspace(look.workspace).filter(log=log, sent=True, day__lte=today)
    sent = set(days.values_list("day", flat=True))
    if not sent:
        return []
    last = max(sent)
    quiet = (today - last).days - 1
    # A site that few crawlers read has days without any, so it is given longer by the most it has had.
    patience = _patience(look.settings.days, sent, _span(last, SETTLED))
    if quiet < patience or _held(_span(last, WEEK), sent) < ENOUGH:
        return []
    if LogBatch.objects.in_workspace(look.workspace).filter(log=log, upload=None).exists():
        # Something came, and only counting it shows for which days.
        raise CannotSay("Some requests are still waiting to be counted.")
    still = timezone.now() - log.received_at < DAY * look.settings.days
    return [
        Found(
            title="Crawler logs stopped arriving",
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
