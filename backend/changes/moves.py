"""Pages that moved: an old address and a new one as one page. See docs/decisions/0174.

Everything that shows figures finds a page through `sites.PageUrl`, so pointing an old address at the
new page is the whole join. This does it, keeps what is needed to undo it, and stops the next read from
doing it again once someone has said they are two pages."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from datetime import date, datetime
from urllib.parse import urljoin
from uuid import UUID

from django.db import connection
from django.db.models import Count, Exists, OuterRef, QuerySet, Subquery
from django.utils import timezone

from accounts.models import Workspace
from googledata.properties import GOOGLE_ZONE
from sites import addresses, finding
from sites.models import Page, PageUrl, Site, SitePage, SiteScope

from .marks import Asked, Mark, key_of
from .models import Move

# How many pages a mark names. More are counted.
NAMED = 3
BATCH = 500

Kind = PageUrl.Kind


class Refused(Exception):
    """These two can't be joined or taken apart. The message says why."""


def address_of(site: Site, text: str) -> tuple[str, str, str, str]:
    """What someone typed as (address, key, host, path). A path alone is on the site's own host."""
    text = text.strip()
    if text.startswith("/") and not text.startswith("//"):
        text = urljoin(site.home, text)
    try:
        address = addresses.page_address(text)
    except addresses.Refused as e:
        raise Refused(f"Not an address: {e}") from None
    return address, *addresses.page_key(address)


def same(old: str, new: str) -> bool:
    """Whether two keys differ only in ways every site tidies up, which is no move worth telling."""

    def plain(key: str) -> str:
        host, slash, path = key.partition("/")
        path, mark, asked = path.partition("?")
        return f"{host.removeprefix('www.')}{slash}{path.rstrip('/').lower()}{mark}{asked}"

    return plain(old) == plain(new)


def holder(workspace: Workspace | UUID, key: str) -> UUID | None:
    urls = PageUrl.objects.in_workspace(workspace).filter(key=key)
    return urls.values_list("page_id", flat=True).first()


# --- redirects, as pages are read -------------------------------------------------------------


def kept_apart(workspace_id: UUID, old_key: str, new_key: str, other: UUID | None) -> bool:
    """Whether someone said the page at the old address isn't the one it leads to."""
    said = Move.objects.in_workspace(workspace_id).filter(old_key=old_key, apart=True)
    keys = set(said.values_list("new_key", flat=True))
    if not keys:
        return False
    # The page it was taken apart from may be somewhere else by now.
    held = PageUrl.objects.in_workspace(workspace_id).filter(key__in=keys, page_id=other)
    return new_key in keys or (other is not None and held.exists())


def redirected(page: Page, other: UUID | None, new: str, new_key: str, now: datetime) -> None:
    """A read found the page redirects, and is about to give its addresses to `other`, or to give it a new
    one. In that transaction, with the pages held."""
    old_key = key_of(page.address)
    if old_key is None or same(old_key, new_key):
        return
    _record(
        page.workspace_id,
        (page.address, old_key),
        (new, new_key),
        was_id=page.id if other else None,
        keys=_urls(page.workspace_id, page.id),
        how=Move.How.REDIRECT,
        day=now.astimezone(GOOGLE_ZONE).date(),
    )


def _urls(workspace: Workspace | UUID, page_id: UUID) -> list[list[str]]:
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id=page_id).order_by("key")
    return [list(row) for row in urls.values_list("key", "kind")]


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
    before = Move.objects.in_workspace(workspace).filter(old_key__in=list(keys), was__isnull=False)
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
    if was is None:
        keys = [[old_key, ""]]
        urls.create(workspace=workspace, page_id=to, key=old_key, host=host, path=path, kind=Kind.FORMER)
    else:
        page = Page.objects.in_workspace(workspace).get(id=was)
        # An address the page only used to have leaves by itself. Its own takes the rest with it.
        whole = key_of(page.address) == old_key
        keys = [row for row in _urls(workspace, was) if whole or row[0] == old_key]
        urls.filter(page_id=was, key__in=[key for key, _ in keys]).update(page_id=to, kind=Kind.FORMER)
        if whole:
            _relist(workspace, was, to)
    return _record(
        workspace, (old, old_key), (new, new_key), was_id=was, keys=keys, how=how, day=day, author=author
    )


def part(workspace: Workspace, move: Move) -> None:
    """Undo a join: the old address and all that came with it are their own page again. Call it with both
    held."""
    now = holder(workspace, move.new_key)
    if move.apart or now is None or holder(workspace, move.old_key) != now:
        raise Refused("They aren’t one page any more")
    urls = PageUrl.objects.in_workspace(workspace)
    # What has gone elsewhere since stays there.
    here = set(urls.filter(page_id=now).values_list("key", flat=True))
    keys = [(key, kind) for key, kind in move.keys if key in here]
    page = Page.objects.in_workspace(workspace).get(id=now)
    if key_of(page.address) in {key for key, _ in keys}:
        # The site turned the redirect around, so the page went back to the address it is losing.
        page.address, page.etag, page.last_modified = move.new, "", ""
        page.save(update_fields=["address", "etag", "last_modified"])
        urls.filter(key=move.new_key).update(kind=Kind.CURRENT)
    known = [(key, kind) for key, kind in keys if kind]
    urls.filter(key__in=[key for key, kind in keys if not kind]).delete()
    if known:
        back = _back(workspace, move, {key for key, _ in known})
        for key, kind in known:
            urls.filter(key=key).update(page_id=back, kind=kind)
        # A site that covers only the old address lost it from its list when they were joined.
        for site in Site.objects.in_workspace(workspace):
            _list(site, back)
    move.apart = True
    move.save(update_fields=["apart"])


def _back(workspace: Workspace, move: Move, keys: set[str]) -> UUID:
    """The page the addresses go back to: the one they had, or a new one when it was never apart."""
    was = move.was
    if was is not None:
        own = key_of(was.address)
        if own in keys or (own and holder(workspace, own) == was.id):
            return was.id
    now = timezone.now()
    return Page.objects.create(workspace=workspace, address=move.old, first_seen=now, last_seen=now).id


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
    return Move.objects.in_workspace(workspace).filter(new_key__in=urls.values("key"))


def leads(
    workspace: Workspace, *, was: Collection[UUID] | None = None, now: Collection[UUID] | None = None
) -> dict[UUID, UUID]:
    """The page each page that was joined to another is now. For rows kept by page, which stay with the
    page they are of so that a join can be undone."""
    urls = PageUrl.objects.in_workspace(workspace)
    rows = Move.objects.in_workspace(workspace).filter(apart=False, was__isnull=False)
    if was is not None:
        rows = rows.filter(was_id__in=was)
    if now is not None:
        rows = rows.filter(new_key__in=urls.filter(page_id__in=now).values("key"))
    rows = rows.annotate(now=Subquery(urls.filter(key=OuterRef("new_key")).values("page_id")[:1]))
    # One that still has an address is a page of its own.
    rows = rows.filter(~Exists(urls.filter(page_id=OuterRef("was_id"))), now__isnull=False)
    return dict(rows.values_list("was_id", "now"))


def moved(workspace: Workspace, first: date, last: date) -> dict[UUID, date]:
    """The pages that moved on these days, and when."""
    urls = PageUrl.objects.in_workspace(workspace).filter(key=OuterRef("new_key"))
    rows = Move.objects.in_workspace(workspace).filter(apart=False, day__range=(first, last))
    rows = rows.annotate(now=Subquery(urls.values("page_id")[:1])).filter(now__isnull=False)
    return dict(rows.order_by("day").values_list("now", "day"))


def marks(asked: Asked) -> list[Mark]:
    """One mark a day, as a site that moves house moves every page at once. For one page, each of its own."""
    rows = of_site(asked.workspace, asked.site, asked.page).filter(apart=False, day__isnull=False)
    if asked.first is not None:
        rows = rows.filter(day__gte=asked.first)
    if asked.last is not None:
        rows = rows.filter(day__lte=asked.last)
    if asked.page is not None:
        return [
            Mark("move", str(m.id), m.day, m.day, f"Moved from {m.old}", pages={m.new_key: m.new})
            for m in rows
        ]
    counts = dict(rows.order_by().values("day").annotate(n=Count("id")).values_list("day", "n"))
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
        )
        for day, n in counts.items()
    ]
