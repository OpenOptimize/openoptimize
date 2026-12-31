"""The links between a site's pages, as last read (docs/decisions/0205). Every report on them
starts here, so they agree on what counts.

A link counts when the page it is on is one the site lists and that page stands for itself: not
redirected, canonical to another, or gone. Where it leads is worked out when asked for, so an
address that moves never leaves a stored answer behind.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from uuid import UUID

from django.db.models import QuerySet

from engine import pagefacts, scorer
from googledata import joining

from . import addresses
from .models import LinkCheck, Page, PageLink, PageUrl, Site, SitePage

# The marks of a page that is what it says it is, so its links are the site's.
STANDING = ("", Page.Mark.NOINDEX)
# The marks of a page whose own read says what its address answers.
ANSWERED = (*STANDING, Page.Mark.NOT_OK)
# Answers that mean there is nothing at the address. Not a refusal, which the writer's visitors
# may never see, or a server error, which may be gone tomorrow.
GONE = (404, 410)


@dataclass(frozen=True)
class Coverage:
    """How much of the site its links are known from. A report on half a site misleads."""

    listed: int
    read: int


@dataclass(frozen=True)
class Link:
    source: UUID
    address: str
    anchor: str
    place: str
    nofollow: bool


@dataclass(frozen=True)
class Target:
    """Where a linked address inside the site leads."""

    # None when no page is known there.
    page: UUID | None
    # Where it ends up, when it redirects.
    final: str
    redirected: bool
    status: int | None
    broken: bool
    # Whether what it answers is known at all.
    checked: bool


def listed(workspace_id, site: Site) -> QuerySet:
    """The ids of the pages the site lists."""
    rows = SitePage.objects.in_workspace(workspace_id).filter(site_id=site.id, page__excluded=False)
    return rows.values("page_id")


def _pages(workspace_id, site: Site) -> QuerySet[Page]:
    return Page.objects.in_workspace(workspace_id).filter(id__in=listed(workspace_id, site))


def coverage(workspace_id, site: Site) -> Coverage:
    pages = _pages(workspace_id, site)
    return Coverage(pages.count(), pages.filter(links_version=pagefacts.LINKS_VERSION).count())


def _links(workspace_id, site: Site) -> QuerySet[PageLink]:
    sources = _pages(workspace_id, site).filter(mark__in=STANDING, links_version=pagefacts.LINKS_VERSION)
    return PageLink.objects.in_workspace(workspace_id).filter(page_id__in=sources.values("id"))


def linked(workspace_id, site: Site) -> Iterator[str]:
    """Every address the site's pages link to, once each, other websites' among them."""
    rows = _links(workspace_id, site).values_list("address", flat=True).distinct()
    return rows.iterator(chunk_size=2000)


def links(workspace_id, site: Site) -> Iterator[Link]:
    """Every link on the site's pages, in page order, other websites' among them: `resolve` says
    which stay in the site."""
    rows = _links(workspace_id, site).order_by("page_id", "position")
    fields = ("page_id", "address", "anchor", "place", "nofollow")
    for values in rows.values_list(*fields).iterator(chunk_size=2000):
        yield Link(*values)


def resolve(workspace_id, site: Site, linked_to: Iterable[str]) -> dict[str, Target]:
    """Where each of these addresses leads. Those outside the site are left out."""
    rules = joining.rules_of(workspace_id, site)
    spelled: dict[str, tuple[str, str]] = {}
    for raw in linked_to:
        try:
            address = addresses.page_address(raw)
        except addresses.Refused:
            continue
        key = addresses.page_key(address)
        if rules.in_scope(key[1], key[2]):
            spelled[raw] = (address, key[0])
    checks = {
        c.address: c
        for c in LinkCheck.objects.in_workspace(workspace_id).filter(
            address__in=[address for address, _ in spelled.values()]
        )
    }
    finals = {}
    for address, check in checks.items():
        try:
            finals[address] = addresses.page_key(addresses.page_address(check.final_address or address))[0]
        except addresses.Refused:
            continue
    keys = {key for _, key in spelled.values()} | set(finals.values())
    known = {
        key: (page_id, kind)
        for key, page_id, kind in PageUrl.objects.in_workspace(workspace_id)
        .filter(key__in=keys)
        .values_list("key", "page_id", "kind")
    }
    # A page listed at the very address linked, to tell when it was read since it was asked for.
    read = {
        p["address"]: p
        for p in _pages(workspace_id, site)
        .filter(address__in=list(checks), mark__in=ANSWERED, read_at__isnull=False)
        .values("id", "address", "mark", "status_code", "read_at")
    }
    loose = _loosely(
        workspace_id,
        site,
        [address for address, key in spelled.values() if finals.get(address, key) not in known],
    )
    pages = {
        p["id"]: p
        for p in Page.objects.in_workspace(workspace_id)
        .filter(id__in={*(page_id for page_id, _ in known.values()), *loose.values()})
        .values("id", "address", "mark", "status_code", "read_at")
    }
    out: dict[str, Target] = {}
    for raw, (address, key) in spelled.items():
        check = checks.get(address)
        since = read.get(address)
        if check and since and since["read_at"] > check.checked_at:
            check = None  # the page was read at this very address since
            found = None
            page_id, page = since["id"], since
        else:
            found = known.get(finals.get(address, key) if check else key)
            page_id = found[0] if found else None
            # A looser spelling is only a guess, never made for an address that leads elsewhere
            # or answers that it is not there.
            if not found and (check is None or _there(check)):
                page_id = loose.get(address)
            page = pages.get(page_id)
        if check:
            redirected, status, final = check.redirected, check.status, check.final_address
            checked = redirected or status is not None
        else:
            redirected = bool(found) and found[1] == PageUrl.Kind.REDIRECT
            final = page["address"] if redirected and page else ""
            status = page["status_code"] if page and page["mark"] in ANSWERED else None
            checked = redirected or status is not None
        out[raw] = Target(page_id, final, redirected, status, status in GONE, checked)
    return out


def _there(check: LinkCheck) -> bool:
    """Whether nothing is known against the address itself being the page."""
    return not check.redirected and (check.status is None or 200 <= check.status < 300)


def _loosely(workspace_id, site: Site, unknown: list[str]) -> dict[str, UUID]:
    """Addresses no page is known at, matched by the scorer's looser spelling, which passes over a
    closing slash, `www.` and campaign tags, as the editor does (decision 0083)."""
    if not unknown:
        return {}
    pages = list(_pages(workspace_id, site).filter(mark__in=STANDING).values_list("id", "address"))
    keys = scorer.address_keys([*(address for _, address in pages), *unknown])
    at = {}
    for (page_id, _), key in zip(pages, keys, strict=False):
        if key is not None:
            at.setdefault(key, page_id)
    return {a: at[k] for a, k in zip(unknown, keys[len(pages) :], strict=True) if k in at}
