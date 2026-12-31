"""A site that moved to another address: how both did, and which pages came across. See
docs/decisions/0224.

Nothing is fetched here. Redirects are those found when the old site's pages were last read."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from accounts.models import hold_workspace
from googledata import figures, query
from googledata.models import Kind, Source
from googledata.sitepages import Period
from sites import addresses
from sites.models import Page, PageUrl, Site, SitePage

from . import attention, overlap, reading, totals
from .models import SiteMove

DAYS = 28
WEEK = 7
# How far back from the move the chart goes.
LEAD = timedelta(weeks=12)
# Fewer clicks than this last year say nothing about the season, as in `attention`.
ENOUGH = attention.SEASON_CLICKS

State = Literal["missing", "home", "unseen", "across", "waiting"]


class Gone(Exception):
    """No such move, or one of its sites is gone."""


class Refused(Exception):
    """What was asked can't be, with the reason to show."""


@dataclass
class Moved:
    """Old addresses that lead to one new one, or an old one that leads nowhere known."""

    old: list[str]
    to: str | None
    by: Literal["redirect", "address", ""]
    state: State
    # Clicks on all of them before the move, and since on the old ones and on the new one.
    before: int
    now_old: int | None = None
    now_new: int | None = None


@dataclass
class Point:
    start: date
    end: date
    old: int | None
    new: int | None
    total: int | None
    # Some of its days are missing, or it is shorter than the others.
    part: bool = False


@dataclass
class Found:
    move: SiteMove
    # The newest days, and the same weekdays just before the move. `now` is None until there are any.
    now: Period | None = None
    before: Period | None = None
    clicks_before: int | None = None
    clicks_old: int | None = None
    clicks_new: int | None = None
    # Whether any of these can be too low.
    partial: bool = False
    # How much the two changed between the same dates a year before, in percent. None when not known.
    last_year: int | None = None
    points: list[Point] = field(default_factory=list)
    pages: list[Moved] = field(default_factory=list)
    # Those of `missing` not read since the move, so a redirect from them may not be known.
    unread: int = 0
    # Sites that have no figures to show yet, and whether the two have come to share pages.
    waiting: list[UUID] = field(default_factory=list)
    shared: bool = False


# --- keeping them -------------------------------------------------------------------------


def listed(workspace):
    return SiteMove.objects.in_workspace(workspace).order_by("-moved_on", "created", "id")


def _share(workspace, old: UUID, new: UUID) -> bool:
    return bool(overlap.left_out(totals.scopes_of(workspace, [old, new])))


def _hold(workspace) -> set[UUID]:
    """The workspace, then its sites, as decision 0040 has it."""
    if not hold_workspace(workspace.id):
        raise Gone
    rows = Site.objects.in_workspace(workspace).select_for_update(no_key=True).order_by("id")
    return set(rows.values_list("id", flat=True))


def _checked(day: date) -> date:
    # Anywhere on Earth it can be a day later than here.
    if day > (timezone.now() + timedelta(hours=14)).date():
        raise Refused("Choose the day it moved, up to today.")
    return day


@transaction.atomic
def make(workspace, old: UUID, new: UUID, moved_on: date) -> SiteMove:
    if not {old, new} <= _hold(workspace):
        raise Gone
    if old == new:
        raise Refused("Choose two different sites.")
    if _share(workspace, old, new):
        raise Refused(
            "These sites share pages, so clicks would be counted twice. Change what one of them covers first."
        )
    pairs = SiteMove.objects.in_workspace(workspace)
    if pairs.filter(old_id=new, new_id=old).exists():
        raise Refused("This move is already here the other way around.")
    move, _created = pairs.update_or_create(
        old_id=old, new_id=new, defaults={"workspace_id": workspace.id, "moved_on": _checked(moved_on)}
    )
    return move


@transaction.atomic
def redate(workspace, move_id: UUID, moved_on: date) -> SiteMove:
    _hold(workspace)
    move = SiteMove.objects.in_workspace(workspace).select_for_update(of=("self",)).filter(id=move_id).first()
    if move is None:
        raise Gone
    move.moved_on = _checked(moved_on)
    move.save(update_fields=["moved_on"])
    return move


@transaction.atomic
def forget(workspace, move_id: UUID) -> None:
    """The move, and neither of its sites."""
    _hold(workspace)
    if not SiteMove.objects.in_workspace(workspace).filter(id=move_id).delete()[0]:
        raise Gone


# --- how it went --------------------------------------------------------------------------


def periods(moved_on: date, last: date) -> tuple[Period | None, Period]:
    """The newest days since the move, at most 28, and the same weekdays just before it. With no day
    since, the 28 before it alone."""
    since = (last - moved_on).days + 1
    if since < 1:
        end = moved_on - timedelta(days=1)
        return None, (end - timedelta(days=DAYS - 1), end)
    start = last - timedelta(days=min(DAYS, since) - 1)
    # Whole weeks back, to the first that ends before the move.
    back = timedelta(days=-(-since // WEEK) * WEEK)
    return (start, last), (start - back, last - back)


def look(workspace, move: SiteMove) -> Found:
    found = Found(move)
    rows = {row.id: row for row in reading.standing(workspace, {move.old_id, move.new_id})}
    found.waiting = [
        site_id
        for site_id in (move.old_id, move.new_id)
        if site_id not in rows or rows[site_id].state != "ready"
    ]
    found.shared = _share(workspace, move.old_id, move.new_id)
    if move.old_id in found.waiting or found.shared:
        return found
    old, new = rows[move.old_id], rows.get(move.new_id)
    ready = [row for row in (old, new) if row is not None and row.id not in found.waiting]
    last = max(row.reach for row in ready if row.reach)
    found.now, found.before = periods(move.moved_on, last)
    found.points = _points(workspace, move, ready, last)
    _sum(workspace, found, ready)
    found.pages = _pages(workspace, found)
    return found


def _clicks(row: reading.Row | None) -> int | None:
    return row.now["clicks"] if row is not None and row.now else None


def _sum(workspace, found: Found, ready: list[reading.Row]) -> None:
    assert found.before
    move = found.move

    def of(period: Period) -> dict[UUID, reading.Row]:
        return reading.over(workspace, ready, [period])

    def both(said: dict[UUID, reading.Row]) -> int | None:
        have = [clicks for row in said.values() if (clicks := _clicks(row)) is not None]
        return sum(have) if have else None

    before = of(found.before)
    found.clicks_before = both(before)
    # The new site often has nothing before the move, and that is no gap.
    found.partial = before[move.old_id].partial
    if found.now is None:
        return
    now = of(found.now)
    found.clicks_old, found.clicks_new = _clicks(now[move.old_id]), _clicks(now.get(move.new_id))
    found.partial |= len(now) < 2 or any(row.partial or row.now is None for row in now.values())
    then, since = (of((start - query.YEAR, end - query.YEAR)) for start, end in (found.before, found.now))
    # Only from the site there was, with every day of both.
    a, b = then[move.old_id], since[move.old_id]
    # More than a year on, the same dates last year are after the move too, and say nothing.
    settled = found.now[1] - query.YEAR < move.moved_on
    if settled and a.now and b.now and not (a.partial or b.partial) and a.now["clicks"] >= ENOUGH:
        found.last_year = round((b.now["clicks"] / a.now["clicks"] - 1) * 100)


def _points(workspace, move: SiteMove, ready: list[reading.Row], last: date) -> list[Point]:
    first = max(min(row.first for row in ready if row.first), move.moved_on - LEAD)
    if first > last:
        return []
    drawn, step = reading.drawn(workspace, ready, (first, last))
    none = reading.Point(None, None)
    count = ((last - first).days + step) // step
    points = []
    for n in range(count):
        end = last - timedelta(days=(count - 1 - n) * step)
        start = max(first, end - timedelta(days=step - 1))
        old, new = (
            drawn[site_id][n] if drawn.get(site_id) else none for site_id in (move.old_id, move.new_id)
        )
        # A quiet day has no sums, and is not an unknown one.
        a, b = (None if at.now is None else at.now.get("clicks_0") or 0 for at in (old, new))
        have = [v for v in (a, b) if v is not None]
        # Before the move the old site alone says it all. After it, both have to.
        short = old.days < step or (end >= move.moved_on and new.days < step)
        points.append(Point(start, end, a, b, sum(have) if have else None, bool(have) and short))
    return points


# --- page by page -------------------------------------------------------------------------


@dataclass
class _At:
    """An address with figures, over the days before the move and the newest ones."""

    address: str = ""
    before: int = 0
    now: int = 0
    seen_before: bool = False
    seen_now: bool = False


def _by_key(workspace, site_id: UUID, found: Found) -> dict[str, _At]:
    assert found.before
    wanted = [found.before, *([found.now] if found.now else [])]
    pages = figures.kind_figures(workspace, site_id, Source.WEB, None, Kind.PAGE_TOTAL, wanted)
    said: dict[str, _At] = defaultdict(_At)
    if pages is None:
        return said
    for row in query.summed(pages.rows, wanted, "address__key", "address__address"):
        at = said[row["address__key"]]
        # http and https are one page. The name is the one with more clicks, or the first by letter.
        if not at.address or row["address__address"] > at.address:
            at.address = row["address__address"]
        at.before += row["clicks_0"] or 0
        at.seen_before |= bool(row["impressions_0"])
        if found.now:
            at.now += row["clicks_1"] or 0
            at.seen_now |= bool(row["impressions_1"])
    return said


def _split(key: str) -> tuple[str, str]:
    host, slash, path = key.partition("/")
    return host.partition(":")[0], slash + path


class _Matcher:
    """Where each old address leads on the new site."""

    def __init__(self, workspace, move: SiteMove, old: dict[str, _At], new: dict[str, _At]) -> None:
        sites = Site.objects.in_workspace(workspace).in_bulk([move.old_id, move.new_id])
        self.scopes = totals.scopes_of(workspace, [move.new_id])[move.new_id]
        self.old_home, self.new_home = (
            addresses.page_key(sites[site_id].home)[0] for site_id in (move.old_id, move.new_id)
        )
        urls = PageUrl.objects.in_workspace(workspace)
        page_of = dict(urls.filter(key__in=list(old)).values_list("key", "page_id"))
        pages = Page.objects.in_workspace(workspace).filter(id__in=set(page_of.values()))
        told = {
            id_: (address, final if mark == Page.Mark.REDIRECTED else "")
            for id_, address, mark, final in pages.values_list("id", "address", "mark", "final_address")
        }
        since = pages.filter(read_at__date__gte=move.moved_on).values_list("id", flat=True)
        read = set(since)
        self.read = {key for key, page_id in page_of.items() if page_id in read}
        self.redirect: dict[str, str] = {}
        for key, page_id in page_of.items():
            address, final = told[page_id]
            # Taken over by a page of the new site, or marked with where it leads.
            for to in (final, address):
                if to and (at := self._inside(to)) and at != key:
                    self.redirect[key] = to
                    break
        listed = SitePage.objects.in_workspace(workspace).filter(site_id=move.new_id).values("page_id")
        held = urls.filter(page_id__in=listed, kind=PageUrl.Kind.CURRENT)
        self.known = dict(held.values_list("key", "page__address")) | {k: at.address for k, at in new.items()}

    def _inside(self, address: str) -> str | None:
        try:
            key, host, path = addresses.page_key(addresses.page_address(address))
        except addresses.Refused:
            return None
        return key if overlap.holds(self.scopes, host, path) else None

    def _same(self, key: str) -> str | None:
        """The same place under the new home, with or without a slash at the end."""
        old_home, new_home = self.old_home.rstrip("/"), self.new_home.rstrip("/")
        if key.rstrip("/") == old_home:
            rest = ""
        elif key.startswith(f"{old_home}/"):
            rest = key[len(old_home) :]
        else:
            # Another host of the old site: the same path.
            rest = _split(key)[1]
        at = new_home + rest
        other = at.rstrip("/") if at.endswith("/") else f"{at}/"
        return next((k for k in (at, other) if k in self.known), None)

    def of(self, key: str) -> tuple[str | None, str, Literal["redirect", "address", ""]]:
        """The new key, its address, and how it was found."""
        if to := self.redirect.get(key):
            return self._inside(to), to, "redirect"
        same = self._same(key)
        return (same, self.known[same], "address") if same else (None, "", "")

    def only_home(self, key: str, to: str) -> bool:
        """An inner page sent to the front page, where nothing of it is left."""
        return to.rstrip("/") == self.new_home.rstrip("/") and key.rstrip("/") != self.old_home.rstrip("/")


def _pages(workspace, found: Found) -> list[Moved]:
    move = found.move
    old, new = _by_key(workspace, move.old_id, found), _by_key(workspace, move.new_id, found)
    old = {key: at for key, at in old.items() if at.seen_before}
    match = _Matcher(workspace, move, old, new)
    together: dict[str, list[str]] = defaultdict(list)
    pages: list[Moved] = []
    has = found.now is not None

    def add(keys: list[str], to: str | None, by, state: State, at: _At | None = None) -> None:
        keys.sort(key=lambda k: (-old[k].before, k))
        pages.append(
            Moved(
                [old[k].address for k in keys],
                to,
                by,
                state,
                sum(old[k].before for k in keys) + (at.before if at else 0),
                sum(old[k].now for k in keys) if has else None,
                (at.now if at else 0) if has and to else None,
            )
        )

    how: dict[str, tuple[str, Literal["redirect", "address", ""]]] = {}
    home: list[str] = []
    for key in old:
        to, address, by = match.of(key)
        if to is None:
            add([key], None, "", "missing")
            found.unread += key not in match.read
        elif match.only_home(key, to):
            home.append(key)
        else:
            together[to].append(key)
            if by == "redirect" or to not in how:
                how[to] = (address, by)
    for key in home:
        # Each by itself, without the clicks of the home page, which are for the old home page.
        add([key], match.of(key)[1], "redirect", "home")
        pages[-1].now_new = None
    for to, keys in together.items():
        at = new.get(to)
        state: State = "waiting" if not has else "across" if at and at.seen_now else "unseen"
        add(keys, *how[to], state, at)
    pages.sort(key=lambda p: (-(p.before - (p.now_old or 0) - (p.now_new or 0)), -p.before, p.old[0]))
    return pages
