"""What the Crawlers screen shows, from the daily totals. See docs/decisions/0187.

Days are in UTC, as the logs' are. A day with nothing at all from any crawler is a gap and not a
zero: nothing tells a quiet day from one whose log never came.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from django.db.models import BigIntegerField, Count, ExpressionWrapper, F, Max, Min, Q, QuerySet, Sum
from django.db.models.functions import Cast, Concat, Extract
from django.utils import timezone

from googledata import query, sitepages
from sites.models import Page, PageUrl, SitePage

from .counting import spellings
from .known import Kind, everyone
from .models import Check, CrawledAddress, CrawlerDay, CrawlerLog, CrawlerPageDay, LogDay
from .taking import address_digest, as_kept, bare_query

Period = tuple[date, date]
# Leaves out some of the totals by address.
Only = Callable[[QuerySet], QuerySet]
# More days than this are drawn by the week.
POINTS_MAX = 92
# A log that holds the address of a proxy in front of the site fails nearly every check. Fewer than
# this many say nothing.
SUSPECT_LEAST = 20
SUSPECT_SHARE = 0.9
# How many crawlers a row names.
NAMED = 4
# Every word is looked for in every address, so many would take a long time.
WORDS_MAX = 20

CHECKS: dict[str, tuple[str, ...]] = {
    # Those shown to be someone else are left out unless asked for.
    "": (Check.VERIFIED, Check.NONE),
    "verified": (Check.VERIFIED,),
    "failed": (Check.FAILED,),
    "all": (Check.VERIFIED, Check.NONE, Check.FAILED),
}


@dataclass(frozen=True)
class Asked:
    """What the figures are narrowed to."""

    kind: str = ""
    crawler: str = ""
    check: str = ""
    # Pictures, scripts, feeds and the like too, and not only pages.
    files: bool = False

    @property
    def crawlers(self) -> list[str] | None:
        """The crawlers wanted, or None for every one."""
        if self.crawler:
            return [self.crawler]
        if self.kind:
            kinds = (Kind.AI_ANSWERS, Kind.AI_TRAINING) if self.kind == "ai" else (self.kind,)
            return [c.id for c in everyone().values() if c.kind in kinds]
        return None


def kind_of(crawler: str) -> str:
    known = everyone().get(crawler)
    return known.kind if known else Kind.OTHER


def days_held(log: CrawlerLog) -> list[date]:
    rows = LogDay.objects.in_workspace(log.workspace_id).filter(log=log)
    return sorted(rows.values_list("day", flat=True))


def dates(held: list[date], span: str, compare: str) -> sitepages.Dates:
    """The dates asked for, up to yesterday, the last whole day: today's figures would look like a fall.
    When a log stopped before that, the days since are missing and have to look it. On the first day there
    is only today. Nothing is compared with dates that have nothing at all, or when these have nothing."""
    yesterday = timezone.now().astimezone(UTC).date() - timedelta(days=1)
    said = sitepages.dates(held[0], yesterday if held[0] <= yesterday else held[-1], span, compare)
    if len(said.periods) > 1 and not all(any_held(held, period) for period in said.periods):
        return replace(said, periods=said.periods[:1])
    return said


def any_held(held: Iterable[date], period: Period) -> bool:
    """Whether anything came in on these dates. If not, nothing is known of them, not even a zero."""
    return any(period[0] <= day <= period[1] for day in held)


def _within(period: Period) -> Q:
    return Q(day__range=period)


def _either(periods: Iterable[Period]) -> Q:
    wanted = Q()
    for period in periods:
        wanted |= _within(period)
    return wanted


def _sums(periods: list[Period]) -> dict[str, Sum]:
    return {f"n{at}": Sum("requests", filter=_within(period), default=0) for at, period in enumerate(periods)}


def _site_rows(log: CrawlerLog, asked: Asked, *, checked: bool = True) -> QuerySet[CrawlerDay]:
    rows = CrawlerDay.objects.in_workspace(log.workspace_id).filter(log=log)
    return _narrowed(rows, asked, "page", checked)


def _page_rows(log: CrawlerLog, asked: Asked, *, checked: bool = True) -> QuerySet[CrawlerPageDay]:
    rows = CrawlerPageDay.objects.in_workspace(log.workspace_id).filter(log=log)
    return _narrowed(rows, asked, "address__page", checked)


def _narrowed(rows: QuerySet, asked: Asked, page: str, checked: bool) -> QuerySet:
    if asked.crawlers is not None:
        rows = rows.filter(crawler__in=asked.crawlers)
    if checked:
        rows = rows.filter(check_state__in=CHECKS[asked.check])
    return rows if asked.files else rows.filter(**{page: True})


# --- over time ------------------------------------------------------------------------------------


@dataclass
class Point:
    start: date
    end: date
    # Requests by kind. None when no day of it has anything.
    now: dict[str, int] | None
    # Some of its days have nothing.
    part: bool


def _by_day(rows: QuerySet, periods: list[Period]) -> dict[date, dict[str, int]]:
    found: dict[date, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    summed = rows.filter(_either(periods)).values_list("day", "crawler").annotate(n=Sum("requests"))
    for day, crawler, n in summed.order_by():
        found[day][kind_of(crawler)] += n
    return found


def points(by_day: dict[date, dict[str, int]], period: Period, held: Collection[date]) -> list[Point]:
    first, last = period
    step = 1 if (last - first).days < POINTS_MAX else 7
    found, end = [], last
    while end >= first:
        # Counted from the newest day, so the last week drawn is always a whole one.
        start = max(first, end - timedelta(days=step - 1))
        days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        have = [day for day in days if day in held]
        now = {k.value: sum(by_day.get(d, {}).get(k, 0) for d in have) for k in Kind} if have else None
        found.append(Point(start, end, now, part=bool(have) and len(have) < len(days)))
        end = start - timedelta(days=1)
    return found[::-1]


def chart(log: CrawlerLog, asked: Asked, periods: list[Period], held: Collection[date]) -> dict[str, Any]:
    by_day = _by_day(_site_rows(log, asked), periods)

    def total(period: Period) -> dict[str, int]:
        start, end = period
        return {k.value: sum(n.get(k, 0) for d, n in by_day.items() if start <= d <= end) for k in Kind}

    return {
        "now": total(periods[0]) if any_held(held, periods[0]) else None,
        "before": total(periods[1]) if len(periods) > 1 else None,
        "points": points(by_day, periods[0], held),
    }


# --- who ------------------------------------------------------------------------------------------


def crawlers(log: CrawlerLog, asked: Asked, periods: list[Period]) -> list[dict[str, Any]]:
    """Each crawler that came, with what its checks said. That is of every request in its name,
    whichever are being shown."""
    said: dict[str, dict[str, Any]] = {}
    rows = _site_rows(log, asked, checked=False).filter(_either(periods))
    shown = CHECKS[asked.check]
    summed = rows.values("crawler", "check_state").annotate(
        **_sums(periods),
        bad=Sum("requests", filter=_within(periods[0]) & Q(status__gte=400), default=0),
        last=Max("last_at", filter=_within(periods[0])),
    )
    for row in summed.order_by():
        known = everyone().get(row["crawler"])
        one = said.setdefault(
            row["crawler"],
            {
                "id": row["crawler"],
                "name": known.name if known else row["crawler"],
                "maker": known.maker if known else "",
                "kind": kind_of(row["crawler"]),
                "about": known.about if known else "",
                "now": 0,
                "before": 0 if len(periods) > 1 else None,
                "errors": 0,
                "last": None,
                "checks": {c.value: 0 for c in Check},
            },
        )
        one["checks"][row["check_state"]] = row["n0"]
        if row["check_state"] not in shown:
            continue
        one["now"] += row["n0"]
        one["errors"] += row["bad"]
        if one["before"] is not None:
            one["before"] += row["n1"]
        one["last"] = max(filter(None, (one["last"], row["last"])), default=None)
    pages = _page_rows(log, asked).filter(_within(periods[0])).values_list("crawler")
    of_pages = dict(pages.annotate(n=Count("address", distinct=True)).order_by())
    for one in said.values():
        one["pages"] = of_pages.get(one["id"], 0)
    kept = [one for one in said.values() if one["now"] or one["before"] or one["checks"][Check.FAILED]]
    return sorted(kept, key=lambda one: (-one["now"], one["name"].casefold()))


def suspect(log: CrawlerLog, period: Period) -> bool:
    """Whether so much fails that the addresses in the log are more likely to be wrong. Of everything that
    came: one crawler that many pretend to be says nothing about the log."""
    rows = CrawlerDay.objects.in_workspace(log.workspace_id).filter(_within(period), log=log)
    said = dict(rows.order_by().values_list("check_state").annotate(n=Sum("requests")))
    failed = said.get(Check.FAILED, 0)
    checked = failed + said.get(Check.VERIFIED, 0)
    return checked >= SUSPECT_LEAST and failed / checked >= SUSPECT_SHARE


# --- answers --------------------------------------------------------------------------------------


def statuses(log: CrawlerLog, asked: Asked, periods: list[Period]) -> list[dict[str, Any]]:
    """Each status code given, and to how many pages."""
    rows = _site_rows(log, asked).filter(_either(periods)).values("status").annotate(**_sums(periods))
    pages = _page_rows(log, asked).filter(_within(periods[0])).values_list("status")
    of_pages = dict(pages.annotate(n=Count("address", distinct=True)).order_by())
    return [
        {
            "status": row["status"],
            "now": row["n0"],
            "before": row["n1"] if len(periods) > 1 else None,
            "pages": of_pages.get(row["status"], 0),
        }
        for row in rows.order_by("status")
    ]


# --- pages ----------------------------------------------------------------------------------------


@dataclass
class Row:
    """An address crawlers asked for."""

    address: CrawledAddress
    now: int
    before: int | None
    last: datetime
    # The answer given to the last request.
    status: int
    # The ones that asked most, and how many there were.
    crawlers: list[str] = field(default_factory=list)
    of: int = 0
    # The site's own page there, if it is one, with its title.
    page: UUID | None = None
    title: str = ""

    @property
    def url(self) -> str:
        return f"https://{self.address.host}{self.address.path}"


SORTS = {"requests": "n0", "last": "last", "crawlers": "of", "address": "spelled"}


def _status(status: str) -> Q:
    """`404`, or `4` for every one from 400 to 499. `errors` is all from 400 up, as they are counted."""
    if status == "errors":
        return Q(status__gte=400)
    if len(status) == 1:
        return Q(status__range=(int(status) * 100, int(status) * 100 + 99))
    return Q(status=int(status)) if status else Q()


def bare(search: str) -> str:
    """What someone pasted, as an address is kept: without https:// or the part after #."""
    # The database takes no zero byte, and no address has one.
    said = search.replace("\0", "").strip()
    for start in ("https://", "http://"):
        said = said.removeprefix(start)
    return said.split("#", 1)[0]


def _words(search: str) -> list[str]:
    words = bare(search).split()
    if len(words) > WORDS_MAX:
        raise query.Refused(f"Search for {WORDS_MAX} words or fewer.")
    return words


def _searched(rows: QuerySet, search: str, host: str, path: str) -> QuerySet:
    rows = rows.annotate(spelled=Concat(F(host), F(path)))
    for word in _words(search):
        rows = rows.filter(spelled__icontains=word)
    return rows


def _asked_for(log: CrawlerLog, asked: Asked, periods: list[Period], search: str, status: str) -> QuerySet:
    rows = _page_rows(log, asked).filter(_status(status)).exclude(address__host="")
    return _searched(rows.filter(_either(periods)), search, "address__host", "address__path")


def _summed(rows: QuerySet, periods: list[Period], sort: str, down: bool) -> QuerySet:
    summed = (
        rows.values("address_id", "spelled")
        .annotate(
            **_sums(periods),
            last=Max("last_at", filter=_within(periods[0])),
            of=Count("crawler", distinct=True, filter=_within(periods[0])),
        )
        .filter(n0__gt=0)
    )
    order = SORTS[sort]
    return summed.order_by(F(order).desc() if down else F(order).asc(), "spelled", "address_id")


@dataclass
class Line:
    """An address in an export."""

    title: str
    address: str
    now: int
    before: int | None
    of: int
    last: datetime
    status: int


def every_page(
    log: CrawlerLog,
    asked: Asked,
    periods: list[Period],
    *,
    search: str = "",
    status: str = "",
    sort: str = "requests",
    down: bool = True,
    only: Only | None = None,
) -> Iterable[Line]:
    """All of them, for an export. There can be hundreds of thousands, so they are one question, with the
    last answer worked out in it: the time and the status as one number, and the highest of those."""
    at = Cast(Extract("last_at", "epoch") * 1_000_000, BigIntegerField())
    both = ExpressionWrapper(at * 1000 + F("status"), output_field=BigIntegerField())
    mark = Max(both, filter=_within(periods[0]))
    rows = _asked_for(log, asked, periods, search, status)
    rows = _summed(only(rows) if only else rows, periods, sort, down).annotate(mark=mark)
    titles = _titles(log)
    compared = len(periods) > 1
    for row in rows.values_list("spelled", "n0", "n1" if compared else "n0", "of", "last", "mark"):
        at, now, before, of, last, last_mark = row
        beside = before if compared else None
        yield Line(titles.get(at, ""), f"https://{at}", now, beside, of, last, last_mark % 1000)


def _titles(log: CrawlerLog) -> dict[str, str]:
    urls = PageUrl.objects.in_workspace(log.workspace_id).filter(page__in=_own_pages(log).values("id"))
    named = urls.values_list("key", "page__title", "page__h1")
    return {key: " ".join((title or h1).split()) for key, title, h1 in named}


def pages(
    log: CrawlerLog,
    asked: Asked,
    periods: list[Period],
    *,
    search: str = "",
    status: str = "",
    sort: str = "requests",
    down: bool = True,
    size: int,
    page: int = 1,
    offset: int | None = None,
    only: Only | None = None,
) -> tuple[list[Row], int, int]:
    """The addresses asked for in these dates, how many there are, and which page of them this is:
    the last, when there are fewer than it was asked for. With an offset, those from there on."""
    rows = _asked_for(log, asked, periods, search, status)
    rows = only(rows) if only else rows
    summed = _summed(rows, periods, sort, down)
    total = summed.count()
    page = min(max(page, 1), max(1, -(-total // size)))
    start = (page - 1) * size if offset is None else offset
    found = list(summed[start : start + size])
    ids = [row["address_id"] for row in found]
    addresses = CrawledAddress.objects.in_workspace(log.workspace_id).in_bulk(ids) if ids else {}
    details = _details(rows.filter(_within(periods[0])), ids)
    listed = _listed(log, addresses.values())
    out = []
    for row in found:
        address = addresses[row["address_id"]]
        by, last = details[address.id]
        own = listed.get(f"{address.host}{address.path}")
        out.append(
            Row(
                address,
                row["n0"],
                row["n1"] if len(periods) > 1 else None,
                row["last"],
                last[1],
                [c for c, _n in by[:NAMED]],
                len(by),
                *(own or (None, "")),
            )
        )
    return out, total, page


def _details(rows: QuerySet, ids: list[int]) -> dict[int, tuple[list[tuple[str, int]], tuple]]:
    """For each address, the crawlers that asked, most first, and the last answer given."""
    by: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    last: dict[int, tuple] = {}
    # In parts, so a whole export isn't one question with a hundred thousand ids in it.
    for start in range(0, len(ids), 5_000):
        some = rows.filter(address_id__in=ids[start : start + 5_000]).order_by()
        said = some.values_list("address_id", "crawler", "status").annotate(
            n=Sum("requests"), at=Max("last_at")
        )
        for address, crawler, status, n, at in said:
            by[address][crawler] += n
            last[address] = max(last.get(address, (at, status)), (at, status))
    return {
        address: (sorted(found.items(), key=lambda one: (-one[1], one[0])), last[address])
        for address, found in by.items()
    }


def _listed(log: CrawlerLog, addresses: Iterable[CrawledAddress]) -> dict[str, tuple[UUID, str]]:
    """The site's own pages at these addresses."""
    keys = [f"{a.host}{a.path}" for a in addresses]
    found: dict[str, tuple[UUID, str]] = {}
    for start in range(0, len(keys), 5_000):
        urls = PageUrl.objects.in_workspace(log.workspace_id).filter(key__in=keys[start : start + 5_000])
        own = urls.filter(page__in=_own_pages(log).values("id"))
        for key, page_id, title, h1 in own.values_list("key", "page_id", "page__title", "page__h1"):
            found[key] = page_id, " ".join((title or h1).split())
    return found


def _own_pages(log: CrawlerLog) -> QuerySet[Page]:
    listed = SitePage.objects.in_workspace(log.workspace_id).filter(site_id=log.site_id).values("page_id")
    return Page.objects.in_workspace(log.workspace_id).filter(id__in=listed, excluded=False)


def elsewhere(log: CrawlerLog, asked: Asked, period: Period) -> int:
    """Requests for addresses past the most that are kept apart. They are in every total."""
    return (
        _page_rows(log, asked)
        .filter(_within(period), address__host="")
        .aggregate(n=Sum("requests", default=0))["n"]
    )


# --- pages nobody asked for -----------------------------------------------------------------------


@dataclass(frozen=True)
class Missed:
    """A page of the site no crawler asked for in the dates."""

    id: UUID
    address: str
    title: str
    # When one last did, before or after them.
    last: date | None


def missed(
    log: CrawlerLog,
    asked: Asked,
    period: Period,
    *,
    search: str = "",
    size: int | None = None,
    page: int = 1,
    offset: int | None = None,
) -> tuple[list[Missed], int, int, int]:
    """The pages in the site's sitemaps nobody asked for, how many, which page of them this is, and how
    many pages the site has. One asked for by any address it is known by was asked for."""
    own = _own_pages(log)
    everything = own.count()
    came = _page_rows(log, Asked(asked.kind, asked.crawler, asked.check, files=True)).filter(_within(period))
    asked_for = _pages_asked_for(log, came)
    rows = own.exclude(id__in=asked_for)
    for word in _words(search):
        rows = rows.filter(Q(address__icontains=word) | Q(title__icontains=word))
    total = rows.count()
    if size:
        page = min(max(page, 1), max(1, -(-total // size)))
    rows = rows.order_by("address", "id").values_list("id", "address", "title", "h1")
    start = (page - 1) * (size or 0) if offset is None else offset
    found = list(rows[start : start + size] if size else rows)
    last = last_asked(log, asked, [row[0] for row in found])
    return (
        [Missed(i, a, " ".join((t or h).split()), last.get(i)) for i, a, t, h in found],
        total,
        page,
        everything,
    )


def _pages_asked_for(log: CrawlerLog, rows: QuerySet[CrawlerPageDay]) -> QuerySet:
    addresses = CrawledAddress.objects.in_workspace(log.workspace_id).filter(
        id__in=rows.order_by().values("address_id")
    )
    keys = addresses.annotate(key=Concat(F("host"), F("path"))).values("key")
    return PageUrl.objects.in_workspace(log.workspace_id).filter(key__in=keys).values("page_id")


def last_asked(log: CrawlerLog, asked: Asked, ids: list[UUID]) -> dict[UUID, date]:
    """The last day each page was asked for, of all there is."""
    page_at = {address: page for page, rows in _of_pages(log, ids).items() for address in rows}
    said = _page_rows(log, Asked(asked.kind, asked.crawler, asked.check, files=True))
    days = said.filter(address_id__in=list(page_at)).values_list("address_id").annotate(day=Max("day"))
    found: dict[UUID, date] = {}
    for address, day in days.order_by():
        page = page_at[address]
        found[page] = max(found.get(page, day), day)
    return found


def _of_pages(log: CrawlerLog, ids: list[UUID]) -> dict[UUID, list[int]]:
    """The crawled addresses that are each page's."""
    urls = PageUrl.objects.in_workspace(log.workspace_id).filter(page_id__in=ids)
    page_at = {key: page for key, page in urls.values_list("key", "page_id")}
    rows = CrawledAddress.objects.in_workspace(log.workspace_id).filter(log=log)
    spelled = rows.annotate(key=Concat(F("host"), F("path"))).filter(key__in=list(page_at))
    found: dict[UUID, list[int]] = defaultdict(list)
    for id_, key in spelled.values_list("id", "key"):
        found[page_at[key]].append(id_)
    return found


# --- one page -------------------------------------------------------------------------------------


def history(log: CrawlerLog, addresses: list[int], periods: list[Period], held: list[date]) -> dict[str, Any]:
    """Who asked for one page, when, and what they were given. Those shown to be someone else are
    counted apart."""
    every = CrawlerPageDay.objects.in_workspace(log.workspace_id).filter(log=log, address_id__in=addresses)
    real = every.filter(check_state__in=CHECKS[""])
    by_day = _by_day(real, periods[:1])
    said: dict[str, dict[str, Any]] = {}
    inside = real.filter(_within(periods[0])).values_list("crawler", "status")
    for crawler, status, n, at in inside.annotate(n=Sum("requests"), at=Max("last_at")).order_by():
        one = said.setdefault(crawler, {"requests": 0, "last": at, "status": status})
        one["requests"] += n
        if at > one["last"]:
            one["last"], one["status"] = at, status
    known = everyone()
    ends = real.aggregate(first=Min("day"), last=Max("last_at"))
    fakes = every.filter(_within(periods[0]), check_state=Check.FAILED)
    return {
        "points": points(by_day, periods[0], held),
        "crawlers": sorted(
            (
                {"id": c, "name": known[c].name if c in known else c, "kind": kind_of(c), **one}
                for c, one in said.items()
            ),
            key=lambda one: (-one["requests"], one["name"]),
        ),
        "requests": sum(one["requests"] for one in said.values()),
        "last": ends["last"],
        "failed": fakes.aggregate(n=Sum("requests", default=0))["n"],
    }


def of_page(log: CrawlerLog, page_id: UUID) -> list[int]:
    return _of_pages(log, [page_id]).get(page_id, [])


def address_at(log: CrawlerLog, at: str) -> CrawledAddress | None:
    """The row for an address given as its host and path."""
    host, slash, path = bare(at).partition("/")
    rows = CrawledAddress.objects.in_workspace(log.workspace_id).filter(log=log)
    return rows.filter(digest=address_digest(host.lower(), slash + path)).first() if host else None


def page_at(log: CrawlerLog, key: str) -> UUID | None:
    urls = PageUrl.objects.in_workspace(log.workspace_id).filter(
        key=key, page__in=_own_pages(log).values("id")
    )
    return urls.values_list("page_id", flat=True).first()


@dataclass(frozen=True)
class Place:
    """What is known of an address someone typed."""

    # As it is kept.
    key: str
    page: UUID | None
    address: CrawledAddress | None
    # Only the address without the values after its `?` is known, as those aren't kept.
    cut: bool = False
    # A page, and there are requests kept without the values that may have been for it.
    maybe: bool = False


def place_at(log: CrawlerLog, typed: str) -> Place | None:
    """The page or address meant, however it is spelled, or None when neither is known."""
    said = re.sub(r"^https?://", "", typed.replace("\0", "").strip(), flags=re.IGNORECASE).split("#", 1)[0]
    host, rest = re.fullmatch(r"([^/?]*)(.*)", said, re.DOTALL).groups()
    host = re.sub(r":(80|443)$", "", host.lower())
    path, _mark, asked = rest.partition("?")
    try:
        paths = list(dict.fromkeys((path or "/", as_kept(path or "/"))))
    except UnicodeError:
        return None
    whole = [key for p in paths for key in spellings(host, f"{p}?{asked}" if asked else p)]
    ends = [f"{p}?{bare_query(asked)}" for p in paths] if asked else []
    bare = [key for end in ends for key in spellings(host, end)]
    page_of = dict(
        PageUrl.objects.in_workspace(log.workspace_id)
        .filter(key__in=whole, page__in=_own_pages(log).values("id"))
        .values_list("key", "page_id")
    )
    digests = {key: address_digest(host, key.removeprefix(host)) for key in (*whole, *bare)}
    rows = CrawledAddress.objects.in_workspace(log.workspace_id).filter(log=log, digest__in=digests.values())
    kept = {row.digest: row for row in rows}
    for keys in (whole, bare):
        page_key = next((key for key in keys if key in page_of), None)
        row = next((kept[digests[key]] for key in keys if digests[key] in kept), None)
        if page_key or row:
            key = page_key or f"{row.host}{row.path}"
            maybe = keys is whole and any(digests[each] in kept for each in bare)
            return Place(key, page_of.get(page_key), row, keys is bare, maybe)
    return None


def ever(log: CrawlerLog) -> list[str]:
    """Every crawler that has asked for anything."""
    rows = CrawlerDay.objects.in_workspace(log.workspace_id).filter(log=log)
    return list(rows.order_by().values_list("crawler", flat=True).distinct())
