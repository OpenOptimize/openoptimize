"""The alert checks for internal links: links that are broken, and pages that lost every link
(docs/decisions/0209). The link check job says when there is something new to look at."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from django.db.models import Max
from ninja import Field, Schema

from alerts import groups
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, What, subject_of
from engine import pagefacts

from . import addresses, linkgraph, linkreport
from .models import LinkCheck, Page, PageLink, Site, SitePage

# Stored in the alerts, so never changed.
SOURCE = "links"
# Pages whose last read got nothing. Their links are not in the graph, and may well still be there.
UNREADABLE = (Page.Mark.FAILED, Page.Mark.REFUSED)


class Broken(Schema):
    least: int = Field(default=1, ge=1, title="Minimum pages linking to it")


class Lost(Schema):
    least: int = Field(default=1, ge=1, title="Minimum pages before an alert")


def newest(workspace, site_id: UUID) -> date | None:
    """The last day a page's links were read or checked. None when none ever were."""
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None or not linkgraph.coverage(workspace.id, site).read:
        return None
    read = Page.objects.in_workspace(workspace).filter(id__in=linkgraph.listed(workspace.id, site))
    days = [
        read.aggregate(at=Max("read_at"))["at"],
        LinkCheck.objects.in_workspace(workspace).aggregate(at=Max("checked_at"))["at"],
    ]
    return max((d.date() for d in days if d), default=None)


def _key(address: str) -> str:
    return addresses.page_key(addresses.page_address(address))[0]


def _out_of_sight(workspace_id, site: Site, **where) -> tuple[dict[str, set[UUID]], set[UUID]]:
    """What the pages that could not be read this time linked to when last read: each address with
    the pages that had it, and the pages the addresses lead to. Nothing about these is known to have
    changed."""
    pages = Page.objects.in_workspace(workspace_id).filter(
        id__in=linkgraph.listed(workspace_id, site), mark__in=UNREADABLE
    )
    links = PageLink.objects.in_workspace(workspace_id).filter(page__in=pages, **where)
    rows = list(links.values_list("address", "page_id").distinct())
    targets = linkgraph.resolve(workspace_id, site, list({address for address, _ in rows}))
    had: dict[str, set[UUID]] = {}
    for address, page_id in rows:
        if address in targets:
            had.setdefault(_key(address), set()).add(page_id)
    return had, {t.page for t in targets.values() if t.page}


def _apart(look: Look, found: dict[str, list[str]], held: set[str]) -> dict[str, list[str]]:
    """A held alert stays as it is, so what is new and would join it goes in one of its own."""
    seen = {k for alert in look.going.values() for k in alert.members}
    new = []
    for subject in [s for s in found if subject_of(s) in held]:
        new += [k for k in found.pop(subject) if k not in seen]
    if new:
        taken = {*look.going, *look.ended, *found}
        spare, n = f"new.{look.day}", 1
        while spare in taken:
            n += 1
            spare = f"new.{look.day}.{n}"
        found[spare] = new
    return found


def broken(look: Look) -> list[Found]:
    built = linkreport.build(look.workspace.id, look.site)
    if not built.coverage.read:
        raise CannotSay("No pages have been read yet. Choose Read pages in Settings → Sites.")
    unseen = _out_of_sight(look.workspace.id, look.site)[0]
    found = {_key(f.address): f for f in built.broken}
    # A page that could not be read this time still has the link, as far as anyone knows.
    for key, fault in found.items():
        fault.sources |= unseen.get(key, set()) & built.nodes.keys()
    faults = {key: f for key, f in found.items() if len(f.sources) >= look.settings.least}
    # An address waiting to be asked for again, or only on a page that could not be read, is not
    # known to be fixed.
    unknown = {_key(a) for a in built.waiting} | set(unseen)
    held = {s for s, alert in look.going.items() if (unknown - set(faults)).intersection(alert.members)}
    look.unsure.update(held)
    out = []
    for subject, keys in _apart(look, groups.grouped(look, faults), held).items():
        here = [faults[k] for k in keys]
        items = [
            Item(
                What.PAGE,
                built.nodes[source].address,
                [Figure("Answer of the linked URL", fault.status)],
                page=source,
            )
            for fault in here
            for source in sorted(fault.sources)
        ]
        out.append(
            Found(
                title="A broken link" if len(here) == 1 else f"{len(here)} broken links",
                severity=LOOK,
                subject=subject,
                what="Pages of the site link to a URL that isn't there. "
                + ", ".join(f.address for f in here[:3]),
                figures=[Figure("Broken URLs", len(here)), Figure("Pages to fix", len(items))],
                items=items,
                members=keys,
            )
        )
    return out


def lost(look: Look) -> list[Found]:
    built = linkreport.build(look.workspace.id, look.site)
    # With pages still to read, one of them may be the one that links. A page that can never be read
    # must not stop the check for good.
    listed = Page.objects.in_workspace(look.workspace).filter(
        id__in=linkgraph.listed(look.workspace.id, look.site)
    )
    unread = listed.exclude(mark__in=UNREADABLE).exclude(links_version=pagefacts.LINKS_VERSION)
    if not built.coverage.read or unread.exists():
        raise CannotSay("Not every page's links have been read.")
    listing = SitePage.objects.in_workspace(look.workspace).filter(site=look.site, linked_on__isnull=False)
    had = set(listing.values_list("page_id", flat=True))
    out_of_sight = _out_of_sight(look.workspace.id, look.site, place="text")[1]
    # One that has a link again is known not to be lost, whatever else could not be read.
    unsure = {str(n) for n in out_of_sight if n in built.nodes and not built.nodes[n].in_text}
    held = {s for s, alert in look.going.items() if unsure.intersection(alert.members)}
    # A lost page that can't be read itself is not known to be fixed either.
    unreadable = {
        str(n)
        for n in listed.filter(mark__in=UNREADABLE).values_list("id", flat=True)
        if n in built.nodes and not built.nodes[n].in_text
    }
    held |= {s for s, alert in look.going.items() if unreadable.intersection(alert.members)}
    look.unsure.update(held)
    pages = {
        str(n.id): n
        for n in built.nodes.values()
        if n.id in had and n.live and not n.in_text and n.id != built.home and n.id not in out_of_sight
    }
    # The fewest to speak of counts the new ones: those already in an alert stay in it.
    seen = {k for alert in (*look.going.values(), *look.ended.values()) for k in alert.members}
    new = [k for k in pages if k not in seen]
    keys_ = [k for k in pages if k in seen] + (new if len(new) >= look.settings.least else [])
    out = []
    for subject, keys in _apart(look, groups.grouped(look, keys_), held).items():
        here = [pages[k] for k in keys]
        out.append(
            Found(
                title="A page lost its links" if len(here) == 1 else f"{len(here)} pages lost their links",
                severity=WATCH,
                subject=subject,
                what="Other pages linked to these in their text before, and none does now.",
                figures=[Figure("Pages", len(here))],
                items=[Item(What.PAGE, n.address, page=n.id) for n in here],
                members=keys,
            )
        )
    return out


def remember(workspace_id, site_id: UUID, built: linkreport.Built, day: date) -> None:
    """Note which pages have a link now, so that losing them can be told from never having had any."""
    linked = [n.id for n in built.nodes.values() if n.in_text]
    listing = SitePage.objects.in_workspace(workspace_id).filter(site_id=site_id, page_id__in=linked)
    listing.update(linked_on=day)
