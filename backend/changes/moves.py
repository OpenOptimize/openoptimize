"""Pages that moved: an old address and a new one as one page. See docs/decisions/0174.

Everything that shows figures finds a page through `sites.PageUrl`, so pointing an old address at the
new page is the whole join. This does it, keeps what is needed to undo it, and stops the next read from
doing it again once someone has said they are two pages."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import urljoin
from uuid import UUID

from django.db import connection
from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet, Subquery
from django.utils import timezone

from accounts.models import Workspace
from googledata.properties import GOOGLE_ZONE
from sites import addresses, finding
from sites.models import ADDRESS_MAX, Page, PageUrl, Site, SitePage, SiteScope

from .marks import Asked, Mark, key_of
from .models import Move

# How many pages a mark names. More are counted.
NAMED = 3
BATCH = 500
# A file typed without its site, which would pass for a host.
FILE = re.compile(r"[^/]+\.(html?|php\d?|aspx?|jsp|cfm|pdf)", re.IGNORECASE)

Kind = PageUrl.Kind


class Refused(Exception):
    """These two can't be joined or taken apart. The message says why."""


def address_of(site: Site, text: str) -> tuple[str, str, str, str]:
    """What someone typed as (address, key, host, path). A path alone is on the site's own host."""
    text = text.strip()
    if len(text) > ADDRESS_MAX:
        raise Refused(f"Not an address: it is longer than {ADDRESS_MAX:,} characters")
    if FILE.fullmatch(text.partition("?")[0]):
        raise Refused("Not an address: start it with / or https://")
    if text.startswith("/") and not text.startswith("//"):
        text = urljoin(site.home, text)
    try:
        address = addresses.page_address(text)
    except addresses.Refused as e:
        raise Refused(f"Not an address: {e}") from None
    return address, *addresses.page_key(address)


def plain(key: str) -> str:
    """A key without what every site tidies up."""
    host, slash, path = key.partition("/")
    path, mark, asked = path.partition("?")
    return f"{host.removeprefix('www.')}{slash}{path.rstrip('/').lower()}{mark}{asked}"


def same(old: str, new: str) -> bool:
    """Whether two keys differ only in ways every site tidies up, which is no move worth telling."""
    return plain(old) == plain(new)


def holder(workspace: Workspace | UUID, key: str) -> UUID | None:
    urls = PageUrl.objects.in_workspace(workspace).filter(key=key)
    return urls.values_list("page_id", flat=True).first()


def _placed(workspace: Workspace | UUID) -> QuerySet[Move]:
    """Every move, with the page each of its two addresses leads to."""

    def of(name: str) -> Subquery:
        urls = PageUrl.objects.in_workspace(workspace).filter(key=OuterRef(name))
        return Subquery(urls.values("page_id")[:1])

    rows = Move.objects.in_workspace(workspace)
    return rows.annotate(old_page=of("old_key"), now=of("new_key"))


def live(workspace: Workspace | UUID) -> QuerySet[Move]:
    """Moves whose two addresses are one page."""
    return _placed(workspace).filter(apart=False, old_page=F("now"))


def _settle(workspace: Workspace, keys: Collection[str]) -> None:
    """Forget the moves that stopped being true as these addresses went elsewhere. Kept, one would be true
    again once its two addresses met some other way, and undoing it would undo what nobody meant."""
    about = Q(old_key__in=list(keys)) | Q(new_key__in=list(keys))
    gone = _placed(workspace).filter(about, apart=False).exclude(id__in=live(workspace).values("id"))
    Move.objects.in_workspace(workspace).filter(id__in=list(gone.values_list("id", flat=True))).delete()


# --- redirects, as pages are read -------------------------------------------------------------


def kept_apart(workspace_id: UUID, old_key: str, new_key: str, other: UUID | None) -> bool:
    """Whether someone said the page at the old address isn't the one it leads to. It holds whichever of
    the two redirects, for all that was taken back with the old address, and for the page the other is
    part of by now."""
    said = Move.objects.in_workspace(workspace_id).filter(apart=True)
    rows = [sides for split in said.values_list("split", flat=True) for sides in split]
    if not rows:
        return False
    here, there = plain(old_key), {plain(new_key)}
    if other is not None:
        there |= {plain(key) for key, _ in _urls(workspace_id, other)}
    for taken, left in rows:
        one, two = {plain(key) for key in taken}, {plain(key) for key in left}
        if (here in one and two & there) or (here in two and one & there):
            return True
    return False


def redirected(page: Page, other: UUID | None, new: str, new_key: str, now: datetime) -> None:
    """A read found the page redirects, and is about to give its addresses to `other`, or to give it a new
    one. In that transaction, with the pages held."""
    old_key = key_of(page.address)
    if old_key is None:
        return
    if other == page.id:
        _turn(page, old_key, new_key, now)
        return
    if same(old_key, new_key):
        return
    old = page.address
    _record(
        page.workspace_id,
        (old, old_key),
        (new, new_key),
        was_id=_emptied(page) if other else None,
        keys=_urls(page.workspace_id, page.id),
        lists=_lists(page.workspace_id, page.id),
        how=Move.How.REDIRECT,
        day=now.astimezone(GOOGLE_ZONE).date(),
    )


# The addresses of a page are a tree with the page's own at its root: each move leads from an old address to
# the one it moved to. Undoing a move cuts that one branch, with all that grew on it. Nothing else has to be
# remembered, so it holds in whatever order pages were joined and taken apart.


@dataclass
class Tree:
    # The address each leads to. An alias that never moved leads to the one it came with, or to the root.
    up: dict[str, str]
    moves: dict[str, Move]

    def branch(self, key: str) -> set[str]:
        found, more = {key}, {key}
        while more:
            more = {k for k, to in self.up.items() if to in more} - found
            found |= more
        return found


def _tree(page: Page) -> Tree:
    root = key_of(page.address) or ""
    moves = {move.old_key: move for move in live(page.workspace_id).filter(now=page.id)}
    up = {key: move.new_key for key, move in moves.items()}
    # Those joined while the fewest addresses came along are the nearest to what came with them.
    near = sorted(moves.values(), key=lambda move: (len(move.keys), move.old_key))
    for key, _ in _urls(page.workspace_id, page.id):
        if key != root and key not in moves:
            up[key] = next((m.old_key for m in near if key in dict(m.keys)), root)
    return Tree(up, moves)


@dataclass
class Homes:
    """Which page each address of a tree had to itself. `Move.was` is the old address's, until a redirect
    is turned around: the page with the addresses stays and takes the other's, so `was` is the new
    address's, and the page is the one the last old address on the way had."""

    of: dict[str, Page]
    # The old address the page itself belongs to, when that isn't its own.
    itself: str | None


def _homes(page: Page, tree: Tree) -> Homes:
    ids = {move.was_id for move in tree.moves.values() if move.was_id}
    pages = Page.objects.in_workspace(page.workspace_id).in_bulk(ids)
    urls = PageUrl.objects.in_workspace(page.workspace_id).filter(page_id__in=ids)
    held = set(urls.values_list("page_id", flat=True))
    of, turned = {}, []
    for key, move in tree.moves.items():
        was = pages.get(move.was_id) if move.was_id else None
        if was is None:
            continue
        if was.id == page.id:
            turned.append(key)
        elif was.id not in held:
            own = key_of(was.address)
            if own == move.new_key:
                turned.append(key)
            if own in (key, move.new_key):
                of[own] = was
    itself = next((key for key in turned if key not in of), None)
    if itself is not None:
        of[itself] = page
    return Homes(of, itself)


def _root_home(page: Page, tree: Tree, homes: Homes) -> Page | None:
    """The page that had the address this one is at now."""
    if homes.itself is None:
        return page
    key = key_of(page.address)
    seen = set()
    while key is not None and key not in homes.of and key not in seen:
        seen.add(key)
        # One that only took a new address is the same page at both.
        key = next(
            (
                old
                for old, move in tree.moves.items()
                if move.new_key == key and move.was_id is None and dict(move.keys).get(old)
            ),
            None,
        )
    return homes.of.get(key) if key else None


def _put_right(page: Page, tree: Tree, homes: Homes) -> None:
    """The page no longer stands in for another: it is the one of its old address again."""
    if homes.itself is None:
        return
    for key, move in tree.moves.items():
        home = homes.of.get(key)
        if home is not None and move.was_id != home.id:
            move.was = home
            move.save(update_fields=["was"])
    _rename(page, tree.moves[homes.itself].old)


def _rename(page: Page, address: str) -> None:
    if page.address != address:
        page.address, page.etag, page.last_modified = address, "", ""
        page.save(update_fields=["address", "etag", "last_modified"])


def _emptied(page: Page) -> UUID | None:
    """The page that had the address of one about to give all its addresses away."""
    tree = _tree(page)
    homes = _homes(page, tree)
    home = _root_home(page, tree, homes)
    _put_right(page, tree, homes)
    return home and home.id


def _turn(page: Page, root: str, new_root: str, now: datetime) -> None:
    """The page goes back to an address it had, as the site turned a redirect around. So are the moves
    between the two."""
    tree = _tree(page)
    path = [new_root]
    while path[-1] != root and tree.up.get(path[-1]) not in (None, *path):
        path.append(tree.up[path[-1]])
    all_keys = dict(_urls(page.workspace_id, page.id))
    kept = {key: all_keys.keys() - tree.branch(key) for key in path}
    homes = _homes(page, tree)
    # It is at the new address from now on, so the sites that listed that one list it again.
    first = tree.moves.get(new_root)
    if first is not None and first.lists:
        for site in Site.objects.in_workspace(page.workspace_id).filter(id__in=first.lists):
            if _covers(site, first.old):
                SitePage.objects.in_workspace(page.workspace_id).get_or_create(
                    workspace_id=page.workspace_id, site=site, page_id=page.id
                )
    for key in path:
        move = tree.moves.get(key)
        if move is None:
            continue
        other = Move.objects.in_workspace(page.workspace_id).filter(old_key=move.new_key, new_key=key).first()
        if other is not None:
            move.split = [*other.split, *move.split]
            other.delete()
        if move.was_id == page.id:
            move.was = None
        elif key not in homes.of and (move.was_id or dict(move.keys).get(key) == ""):
            # The old address had no page to itself, so only what this page was is known.
            move.was = page
        move.old, move.old_key, move.new, move.new_key = move.new, move.new_key, move.old, key
        move.keys = [[k, all_keys[k]] for k in sorted(kept[key])]
        move.lists = _lists(page.workspace_id, page.id)
        move.how, move.author, move.day = Move.How.REDIRECT, None, now.astimezone(GOOGLE_ZONE).date()
        move.save()


def _urls(workspace: Workspace | UUID, page_id: UUID) -> list[list[str]]:
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id=page_id).order_by("key")
    return [list(row) for row in urls.values_list("key", "kind")]


def _lists(workspace: Workspace | UUID, page_id: UUID) -> list[str]:
    rows = SitePage.objects.in_workspace(workspace).filter(page_id=page_id).order_by("site_id")
    return [str(site_id) for site_id in rows.values_list("site_id", flat=True)]


def _record(workspace, old: tuple[str, str], new: tuple[str, str], **fields) -> Move:
    """One row for each pair of addresses, whatever happens to them and how often."""
    workspace_id = getattr(workspace, "pk", workspace)
    own = Move.objects.in_workspace(workspace_id).filter(old_key=old[1], new_key=new[1])
    move = own.first() or Move(workspace_id=workspace_id, old_key=old[1], new_key=new[1])
    move.old, move.new, move.apart = old[0], new[0], False
    for name, value in fields.items():
        setattr(move, name, value)
    move.save()
    return move


# --- what someone says --------------------------------------------------------------------------


def hold(workspace: Workspace, keys: Collection[str]) -> None:
    """Everything a join or its undoing writes, in the order of decision 0174. In a transaction that holds
    the workspace. Until it ends, no address changes hands."""
    list(Site.objects.in_workspace(workspace).select_for_update(no_key=True).order_by("id"))
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"pages {workspace.pk}"])
    held = PageUrl.objects.in_workspace(workspace).filter(key__in=list(keys))
    pages = set(held.values_list("page_id", flat=True))
    # Undoing one move can hand back the pages of others on the same page.
    along = PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages).values_list("key", flat=True)
    before = Move.objects.in_workspace(workspace).filter(old_key__in={*keys, *along}, was__isnull=False)
    pages |= set(before.values_list("was_id", flat=True))
    for rows in (
        Page.objects.in_workspace(workspace).filter(id__in=pages),
        PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages),
        SitePage.objects.in_workspace(workspace).filter(page_id__in=pages),
    ):
        list(rows.select_for_update().order_by("id").values_list("id", flat=True))


def join(
    workspace: Workspace, site: Site, old: str, new: str, *, day: date | None, author, how=Move.How.PERSON
) -> Move:
    """Make the page at `old` the page at `new`. Call it with both held."""
    old, old_key, host, path = address_of(site, old)
    new, new_key, *_ = address_of(site, new)
    if old_key == new_key:
        raise Refused("The two addresses are the same")
    to = holder(workspace, new_key)
    listed = SitePage.objects.in_workspace(workspace).filter(site=site, page_id=to, page__excluded=False)
    if to is None or not listed.exists():
        raise Refused("The new address isn’t one of this site’s pages")
    was = holder(workspace, old_key)
    if was == to:
        raise Refused("They are one page already")
    urls = PageUrl.objects.in_workspace(workspace)
    lists: list[str] | None = None
    if was is None:
        keys = [[old_key, ""]]
        urls.create(workspace=workspace, page_id=to, key=old_key, host=host, path=path, kind=Kind.FORMER)
    else:
        page = Page.objects.in_workspace(workspace).get(id=was)
        tree = _tree(page)
        homes = _homes(page, tree)
        if homes.itself in tree.branch(old_key) and key_of(page.address) != old_key:
            # After a redirect was turned around this page is that address's, so each has its own first.
            page = _cut(page, tree, homes, tree.moves[old_key])
            was = page.id
        whole = key_of(page.address) == old_key
        here = _urls(workspace, was)
        keys, lists = here, _lists(workspace, was)
        if not whole:
            # An address the page only used to have leaves with its branch. If it moved here, it is a page of
            # its own when this is undone, and that move is over.
            came, branch = tree.moves.get(old_key), tree.branch(old_key)
            keys = [[key, kind] for key, kind in here if key in branch]
        home = _emptied(page) if whole else None
        urls.filter(page_id=was, key__in=[key for key, _ in keys]).update(page_id=to, kind=Kind.FORMER)
        if whole:
            _relist(workspace, was, to)
            was = home
        elif came:
            # Not the page it was only an alias of.
            own = homes.of.get(old_key)
            was, lists = own and own.id, came.lists
            keys = [[key, dict(came.keys).get(key, kind)] for key, kind in keys]
    said = {"how": how, "day": day, "author": author}
    move = _record(workspace, (old, old_key), (new, new_key), was_id=was, keys=keys, lists=lists, **said)
    _settle(workspace, [key for key, _ in keys])
    return move


def _cut(page: Page, tree: Tree, homes: Homes, move: Move) -> Page:
    """Give the old address, and all that belongs to it, a page of their own: the one it had, if any."""
    workspace_id, urls = page.workspace_id, PageUrl.objects.in_workspace(page.workspace_id)
    here, stood = dict(_urls(workspace_id, page.id)), dict(move.keys)
    taken = tree.branch(move.old_key) & here.keys()
    lists = move.lists if move.lists is not None else _lists(workspace_id, page.id)
    at = timezone.now()

    def made(address: str) -> Page:
        return Page.objects.create(workspace_id=workspace_id, address=address, first_seen=at, last_seen=at)

    back = homes.of.get(move.old_key) or made(move.old)
    if homes.itself in taken:
        # What stays goes to the page that had its address, as this one was another's.
        stays = _root_home(page, tree, homes) or made(page.address)
        _rename(stays, page.address)
        urls.filter(key__in=here.keys() - taken).update(page_id=stays.id)
        _relist(page.workspace, page.id, stays.id)
        _put_right(page, tree, homes)
    for key in taken:
        stands = stood.get(key) or here[key]
        # Only one address can be the page's own.
        stands = here[key] if stands == Kind.CURRENT else stands
        urls.filter(key=key).update(page_id=back.id, kind=Kind.CURRENT if key == move.old_key else stands)
    for site in Site.objects.in_workspace(workspace_id).filter(id__in=lists):
        _list(site, back.id)
    return back


def part(workspace: Workspace, move: Move) -> None:
    """Undo a join: the old address and all that belongs to it are their own page again. Call it with both
    held."""
    now = holder(workspace, move.new_key)
    if move.apart or now is None or holder(workspace, move.old_key) != now:
        raise Refused("They aren’t one page any more")
    page = Page.objects.in_workspace(workspace).get(id=now)
    here = dict(_urls(workspace, now))
    tree = _tree(page)
    homes = _homes(page, tree)
    stood = dict(move.keys)
    taken = tree.branch(move.old_key) & here.keys()
    left = here.keys() - taken
    urls = PageUrl.objects.in_workspace(workspace)
    was = move.was
    if move.old_key in homes.of:
        _cut(page, tree, homes, move)
    elif stood.get(move.old_key) == "" and taken == {move.old_key}:
        # No page had it before.
        urls.filter(key=move.old_key).delete()
    elif was is not None and was.id != now and was.id == holder(workspace, key_of(was.address) or ""):
        # It was an alias of that page, and is again.
        urls.filter(key__in=taken - {move.old_key}).update(page_id=was.id)
        urls.filter(key=move.old_key).update(page_id=was.id, kind=stood.get(move.old_key) or Kind.FORMER)
    else:
        _cut(page, tree, homes, move)
    # Links to what was taken back were counted for the page that stays, and no one removed them.
    stays = urls.filter(key__in=left).values("page_id")
    SitePage.objects.in_workspace(workspace).filter(page_id__in=stays).update(linked_on=None)
    move.apart = True
    sides = [sorted(taken), sorted(left)]
    move.split = [*(split for split in move.split if split != sides), sides]
    move.save(update_fields=["apart", "split"])


def _covers(site: Site, address: str) -> bool:
    scopes = list(SiteScope.objects.in_workspace(site.workspace_id).filter(site=site))
    _key, host, path = addresses.page_key(address)
    return finding.Rules(scopes, site.include, site.exclude, {}).keeps(address, host, path)


def _list(site: Site, page_id: UUID) -> None:
    address = Page.objects.in_workspace(site.workspace_id).values_list("address", flat=True).get(id=page_id)
    if _covers(site, address):
        SitePage.objects.in_workspace(site.workspace_id).get_or_create(
            workspace_id=site.workspace_id, site=site, page_id=page_id
        )


def _relist(workspace: Workspace, was: UUID, to: UUID) -> None:
    """Every site that listed the old page lists the new one instead, if it covers it, as a read would."""
    rows = SitePage.objects.in_workspace(workspace).filter(page_id=was).order_by("id")
    for row in rows.select_related("site"):
        _list(row.site, to)
        SitePage.objects.in_workspace(workspace).filter(id=row.id).delete()


# --- what the app shows ---------------------------------------------------------------------------


def of_site(workspace: Workspace, site: Site, page_id: UUID | None = None) -> QuerySet[Move]:
    """Those whose new address is a page of the site, or is this one."""
    listed = SitePage.objects.in_workspace(workspace).filter(site=site, page__excluded=False)
    if page_id is not None:
        listed = listed.filter(page_id=page_id)
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id__in=listed.values("page_id"))
    rows = _placed(workspace).filter(new_key__in=urls.values("key"))
    # Two that were taken apart can have become one page some other way since.
    split = Q(apart=True) & (Q(old_page__isnull=True) | ~Q(old_page=F("now")))
    return rows.filter(split | Q(apart=False, old_page=F("now")))


def came_to(workspace: Workspace, pages: QuerySet) -> QuerySet:
    """The IDs of the pages that were joined to any of these. For rows kept by page."""
    urls = PageUrl.objects.in_workspace(workspace)
    rows = live(workspace).filter(new_key__in=urls.filter(page_id__in=pages).values("key"))
    # One that still has an address is a page of its own.
    rows = rows.filter(~Exists(urls.filter(page_id=OuterRef("was_id"))), was__isnull=False)
    return rows.values("was_id")


def leads(
    workspace: Workspace, *, was: Collection[UUID] | None = None, now: Collection[UUID] | None = None
) -> dict[UUID, UUID]:
    """The page each page that was joined to another is now. For rows kept by page, which stay with the
    page they are of so that a join can be undone."""
    urls = PageUrl.objects.in_workspace(workspace)
    rows = live(workspace).filter(was__isnull=False)
    if was is not None:
        rows = rows.filter(was_id__in=was)
    if now is not None:
        rows = rows.filter(new_key__in=urls.filter(page_id__in=now).values("key"))
    # One that still has an address is a page of its own.
    rows = rows.filter(~Exists(urls.filter(page_id=OuterRef("was_id"))))
    return dict(rows.values_list("was_id", "now"))


def moved(workspace: Workspace, first: date, last: date) -> set[tuple[UUID, date]]:
    """The pages that moved on these days, and each day one did."""
    return set(live(workspace).filter(day__range=(first, last)).values_list("now", "day"))


def _asked(asked: Asked) -> QuerySet[Move]:
    rows = of_site(asked.workspace, asked.site, asked.page).filter(apart=False, day__isnull=False)
    if asked.first is not None:
        rows = rows.filter(day__gte=asked.first)
    if asked.last is not None:
        rows = rows.filter(day__lte=asked.last)
    return rows


def count(asked: Asked) -> int:
    rows = _asked(asked)
    return rows.count() if asked.page else rows.order_by().values("day").distinct().count()


def marks(asked: Asked) -> list[Mark]:
    """One mark a day, as a site that moves house moves every page at once. For one page, each of its own."""
    rows = _asked(asked)
    if asked.page is not None:
        return [
            Mark("move", str(m.id), m.day, m.day, f"Moved from {m.old}", pages={m.new_key: m.new})
            for m in rows.order_by("-day", "-id")[: asked.newest]
        ]
    days = rows.order_by().values("day").annotate(n=Count("id")).order_by("-day")
    counts = dict(days.values_list("day", "n")[: asked.newest])
    named: dict[date, dict[str, str]] = defaultdict(dict)
    for day, key, new in rows.filter(day__in=[d for d, n in counts.items() if n <= NAMED]).values_list(
        "day", "new_key", "new"
    ):
        named[day][key] = new
    return [
        Mark(
            "move",
            day.isoformat(),
            day,
            day,
            f"{n:,} page{'' if n == 1 else 's'} moved",
            pages=named.get(day),
            many=day not in named,
        )
        for day, n in counts.items()
    ]
