"""A site that moved to another address: how both did, and which pages came across. See
docs/decisions/0224.

Nothing is fetched here. Redirects are those found when the old site's pages were last read."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal
from urllib.parse import parse_qsl
from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import hold_workspace
from changes.models import Move
from googledata import figures, query
from googledata.figures import SETTLED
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

State = Literal["missing", "home", "elsewhere", "broken", "unseen", "across", "waiting"]
By = Literal["redirect", "person", "address", ""]
# Which is said when several old pages went to one: first what may still need a redirect.
RANK: dict[By, int] = {"person": 3, "redirect": 2, "address": 1, "": 0}
# Reads that say nothing of the page, so what the one before them said still stands.
UNSAID = (Page.Mark.FAILED, Page.Mark.REFUSED)


class Gone(Exception):
    """No such move, or one of its sites is gone."""


class Refused(Exception):
    """What was asked can't be, with the reason to show."""


@dataclass
class Moved:
    """Old addresses that lead to one new one, or an old one that leads nowhere known."""

    old: list[str]
    to: str | None
    by: By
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
    # Whether figures of those waiting are in, and only being added up.
    counting: bool = False
    # Other sites that moved to the same new one, whose clicks are in its figures too.
    also: list[UUID] = field(default_factory=list)
    # Other sites the old one moved to, whose clicks are in none of these.
    split: list[UUID] = field(default_factory=list)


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
        raise Refused("You’ve already recorded this move in the other direction.")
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
    found.counting = any(site_id in rows and rows[site_id].state == "counting" for site_id in found.waiting)
    found.shared = _share(workspace, move.old_id, move.new_id)
    others = listed(workspace).exclude(id=move.id)
    found.also = list(others.filter(new_id=move.new_id).values_list("old_id", flat=True))
    found.split = list(others.filter(old_id=move.old_id).values_list("new_id", flat=True))
    if move.old_id in found.waiting or found.shared:
        return found
    old, new = rows[move.old_id], rows.get(move.new_id)
    ready = [row for row in (old, new) if row is not None and row.id not in found.waiting]
    last = _last([row.reach for row in ready if row.reach])
    found.now, found.before = periods(move.moved_on, last)
    first = max(min(row.first for row in ready if row.first), move.moved_on - LEAD)
    chart = (min(first, last), last)
    year = [
        (start - query.YEAR, end - query.YEAR) for start, end in (found.before, found.now or found.before)
    ]
    # The two ways of counting give different numbers, so one is used for everything compared here.
    by = reading.ways(workspace, ready, [chart, found.before, *([found.now] if found.now else []), *year])
    if first <= last:
        found.points = _points(workspace, move, ready, chart, by)
    _sum(workspace, found, ready, by, year)
    found.pages = _pages(workspace, found)
    return found


def _last(reach: list[date]) -> date:
    """The last day known for both. Google is often some days later with one than with the other, and
    that would look like clicks lost. One further behind has stopped, and is left unknown."""
    newest = max(reach)
    return min(day for day in reach if newest - day <= timedelta(days=SETTLED))


def _clicks(row: reading.Row | None) -> int | None:
    return row.now["clicks"] if row is not None and row.now else None


def _sum(workspace, found: Found, ready: list[reading.Row], by: reading.Ways, year: list[Period]) -> None:
    assert found.before
    move = found.move

    def of(period: Period) -> dict[UUID, reading.Row]:
        return reading.over(workspace, ready, [period], by)

    before = of(found.before)
    was = _clicks(before[move.old_id])
    # The new site often has nothing before the move, and that is no gap.
    found.clicks_before = None if was is None else was + (_clicks(before.get(move.new_id)) or 0)
    found.partial = before[move.old_id].partial
    if found.now is None:
        return
    now = of(found.now)
    found.clicks_old, found.clicks_new = _clicks(now[move.old_id]), _clicks(now.get(move.new_id))
    found.partial |= len(now) < 2 or any(row.partial or row.now is None for row in now.values())
    then, since = (of(period) for period in year)
    # Only from the site there was, with every day of both.
    a, b = then[move.old_id], since[move.old_id]
    # More than a year on, the same dates last year are after the move too, and say nothing.
    settled = found.now[1] - query.YEAR < move.moved_on
    if settled and a.now and b.now and not (a.partial or b.partial) and a.now["clicks"] >= ENOUGH:
        found.last_year = round((b.now["clicks"] / a.now["clicks"] - 1) * 100)


def _points(
    workspace, move: SiteMove, ready: list[reading.Row], dates: Period, by: reading.Ways
) -> list[Point]:
    first, last = dates
    drawn, step = reading.drawn(workspace, ready, dates, by)
    began = next((row.first for row in ready if row.id == move.new_id), None)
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
        # Before the move, and until the new site has figures, the old one alone says it all. After
        # that a total needs both, or it would drop on a day only one of them has.
        alone = end < move.moved_on or (began is not None and end < began)
        total = None if a is None or (b is None and not alone) else a + (b or 0)
        short = old.days < step or (end >= move.moved_on and new.days < step)
        points.append(Point(start, end, a, b, total, total is not None and short))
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


def _bare(key: str) -> str:
    return key.partition("?")[0].rstrip("/")


# What is put after a home page's address to say where someone came from. Anything else can name a page.
_CAME_FROM = {"from", "ref", "referrer", "source", "src", "gclid", "gbraid", "wbraid", "fbclid", "msclkid"}


def _only_says_from(key: str) -> bool:
    names = [name.lower() for name, _ in parse_qsl(key.partition("?")[2], keep_blank_values=True)]
    return all(name in _CAME_FROM or name.startswith("utm_") for name in names)


class _Matcher:
    """Where each old address leads."""

    def __init__(self, workspace, move: SiteMove, old: dict[str, _At], new: dict[str, _At]) -> None:
        sites = Site.objects.in_workspace(workspace).in_bulk([move.old_id, move.new_id])
        scopes = totals.scopes_of(workspace, [move.old_id, move.new_id])
        self.old_scopes, self.scopes = scopes[move.old_id], scopes[move.new_id]
        self.old_home, self.new_home = (
            addresses.page_key(sites[site_id].home)[0].rstrip("/") for site_id in (move.old_id, move.new_id)
        )
        urls = PageUrl.objects.in_workspace(workspace)
        page_of = dict(urls.filter(key__in=list(old)).values_list("key", "page_id"))
        pages = Page.objects.in_workspace(workspace).filter(id__in=set(page_of.values()))
        # A read that failed keeps where the last one led.
        leads = {Page.Mark.REDIRECTED, *UNSAID}
        told = {
            id_: (address, final if mark in leads else "")
            for id_, address, mark, final in pages.values_list("id", "address", "mark", "final_address")
        }
        since = pages.filter(read_at__date__gte=move.moved_on).exclude(mark__in=UNSAID)
        # Read before an address outside the site was kept: it leads somewhere, and where isn't known.
        since = since.exclude(mark=Page.Mark.REDIRECTED, final_address="")
        read = set(since.values_list("id", flat=True))
        self.read = {key for key, page_id in page_of.items() if page_id in read}
        # The new site's pages by every address they have had. One it shows now is itself.
        listed = SitePage.objects.in_workspace(workspace).filter(site_id=move.new_id).values("page_id")
        held = urls.filter(page_id__in=listed)
        # A PDF or a picture answers 200, and has only no text to read.
        dead = Q(page__mark=Page.Mark.NOT_OK) & ~Q(page__status_code=200)
        moved_on = Q(page__mark=Page.Mark.REDIRECTED)
        self.known = dict(held.exclude(dead | moved_on).values_list("key", "page__address"))
        self.known |= {key: at.address for key, at in new.items() if at.seen_now or key not in self.known}
        self.seen = {key for key, at in new.items() if at.seen_now}
        gone = held.filter(dead).values_list("key", flat=True)
        self.broken = {key for key in gone if key not in self.seen}
        for key in self.broken:
            self.known.pop(key, None)
        self.home_address = sites[move.new_id].home
        # The new home page may itself lead on, and sites with one for each language send the root to one.
        self.root = self.new_home.partition("/")[0]
        self.fronts = {self.root, self.new_home, _bare(self._front("")[0])}
        self.redirect: dict[str, str] = {}
        for key, page_id in page_of.items():
            address, final = told[page_id]
            # Marked with where it leads, or taken over by the page there.
            to = next((to for to in (final, address) if to and self._leaves(to)), None)
            if to:
                self.redirect[key] = to
        # Joined by someone under Changes, where the site may send nobody there yet.
        taken = {key for key in self.redirect if not self._leaves(told[page_of[key]][1])}
        by_hand = Move.objects.in_workspace(workspace).filter(how=Move.How.PERSON, apart=False)
        self.by_hand: set[str] = set()
        for key, along in by_hand.values_list("old_key", "keys") if taken else ():
            # Every address the page had came with it.
            self.by_hand |= {key, *(own for own, _ in along)} & taken

    def _place(self, address: str) -> tuple[str, str, str] | None:
        try:
            return addresses.page_key(addresses.page_address(address))
        except addresses.Refused:
            return None

    def _leaves(self, address: str) -> bool:
        """Whether it is outside the old site."""
        at = self._place(address)
        return at is not None and not overlap.holds(self.old_scopes, at[1], at[2])

    def _known(self, key: str) -> str | None:
        """The key as the new site has it, with or without a slash at the end."""
        other = key.rstrip("/") if key.endswith("/") else f"{key}/"
        return next((k for k in (key, other) if k in self.known), None)

    def _same(self, key: str) -> str | None:
        """The same place under the new home, or the same path on its host."""
        host = self.new_home.partition("/")[0]
        path = host + _split(key)[1]
        if key.rstrip("/") == self.old_home or key.startswith(f"{self.old_home}/"):
            places = [self.new_home + key[len(self.old_home) :], path]
        else:
            # Another host of the old site, or outside the folder its home page is in.
            places = [path, self.new_home + _split(key)[1]]
        return next((k for place in places if (k := self._known(place))), None)

    def _at(self, key: str) -> tuple[str, str]:
        """The page's own key and address, when the one found is an old address of it."""
        address = self.known[key]
        own = self._place(address)
        return (own[0], address) if own else (key, address)

    def _there(self, to: str) -> tuple[str, str] | None:
        """The key and address it leads to on the new site. A redirect often goes to the domain with
        or without `www.` first, and only its first step outside the old site is kept."""
        at = self._place(to)
        assert at
        key, host, path = at
        # The root above the new home page only leads on to it, whether or not the site covers it.
        if (
            "/" not in _bare(key)
            and _bare(key).removeprefix("www.") == self.root.removeprefix("www.")
            and _only_says_from(key)
        ):
            address = addresses.page_address(to).replace(f"://{_bare(key)}", f"://{self.root}", 1)
            return self.root + key[len(_bare(key)) :], address
        if overlap.holds(self.scopes, host, path):
            return key, to
        twin = host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"
        if not overlap.holds(self.scopes, twin, path):
            return None
        address = addresses.page_address(to).replace(f"://{host}", f"://{twin}", 1)
        return twin + key[len(host) :], address

    def _front(self, key: str) -> tuple[str, str]:
        """The new home page, unless Google shows this very address of it."""
        if key in self.seen:
            return key, self.known[key]
        home = self._known(self.new_home)
        return self._at(home) if home else (addresses.page_key(self.home_address)[0], self.home_address)

    def of(self, key: str) -> tuple[str | None, str, By, Literal["", "elsewhere", "broken"]]:
        """The new key, its address, how it was found, and what is wrong with it."""
        if to := self.redirect.get(key):
            there, by = self._there(to), "person" if key in self.by_hand else "redirect"
            if there is None:
                return to, to, by, "elsewhere"
            if self.front(key) and _bare(there[0]) in self.fronts and _only_says_from(there[0]):
                there = self._front(there[0])
            if there[0] in self.broken:
                return *there, by, "broken"
            known = self._known(there[0])
            return (*(self._at(known) if known else there), by, "")
        if same := self._same(key):
            if self.front(key) and _bare(same) == self.new_home:
                return (*self._front(same), "address", "")
            return (*self._at(same), "address", "")
        if self.front(key):
            if self._known(self.new_home):
                return (*self._front(""), "address", "")
            if {self.new_home, f"{self.new_home}/"} & self.broken:
                return *self._front(""), "address", "broken"
        return None, "", "", ""

    def front(self, key: str) -> bool:
        """The old home page: at its own address or the root of any of the site's hosts, with or
        without where someone came from. A `?p=12` is a page of its own."""
        return (_bare(key) == self.old_home or "/" not in _bare(key)) and _only_says_from(key)

    def only_home(self, key: str, to: str) -> bool:
        """An inner page sent to the front page, or to the root above it, where nothing of it is left."""
        own = "?" in to and to in self.known
        return _bare(to) in self.fronts and _only_says_from(to) and not own and not self.front(key)


def _pages(workspace, found: Found) -> list[Moved]:
    move = found.move
    old, new = _by_key(workspace, move.old_id, found), _by_key(workspace, move.new_id, found)
    old = {key: at for key, at in old.items() if at.seen_before}
    match = _Matcher(workspace, move, old, new)
    together: dict[str, list[str]] = defaultdict(list)
    pages: list[Moved] = []
    # Unknown is never 0: without the site's own figures for these days, no page has any either.
    old_now, new_now = found.clicks_old is not None, found.clicks_new is not None

    def add(keys: list[str], to: str | None, by: By, state: State, at: _At | None = None) -> None:
        keys.sort(key=lambda k: (-old[k].before, k))
        pages.append(
            Moved(
                [old[k].address for k in keys],
                to,
                by,
                state,
                sum(old[k].before for k in keys) + (at.before if at else 0),
                sum(old[k].now for k in keys) if old_now else None,
                (at.now if at else 0) if new_now and state in ("across", "unseen") else None,
            )
        )

    how: dict[str, tuple[str, By]] = {}
    for key in old:
        to, address, by, wrong = match.of(key)
        if to is None:
            add([key], None, "", "missing")
            found.unread += key not in match.read
        elif match.only_home(key, to):
            # Each by itself, without the clicks of the home page, which are for the old home page.
            add([key], address, by, "home")
        elif wrong:
            add([key], address, by, wrong)
        else:
            together[to].append(key)
            if to not in how or RANK[by] > RANK[how[to][1]]:
                how[to] = (address, by)
    for to, keys in together.items():
        at = new.get(to)
        state: State = "waiting" if not new_now else "across" if at and at.seen_now else "unseen"
        add(keys, *how[to], state, at)
    pages.sort(key=lambda p: (-(p.before - (p.now_old or 0) - (p.now_new or 0)), -p.before, p.old[0]))
    return pages
