"""The alert checks for internal links: links that are broken, and pages that lost every link
(docs/decisions/0209). The link check job says when there is something new to look at."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from django.db.models import Max
from ninja import Field, Schema

from alerts import groups
from alerts.registry import LOOK, WATCH, CannotSay, Figure, Found, Item, Look, What, subject_of

from . import addresses, linkgraph, linkreport
from .models import LinkCheck, Page, Site

# Stored in the alerts, so never changed.
SOURCE = "links"


class Broken(Schema):
    least: int = Field(default=1, ge=1, title="Fewest pages linking to it")


class Lost(Schema):
    least: int = Field(default=1, ge=1, title="Fewest pages before an alert")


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


def broken(look: Look) -> list[Found]:
    built = linkreport.build(look.workspace.id, look.site)
    if not built.coverage.read:
        raise CannotSay("No page's links have been read yet.")
    faults = {_key(f.address): f for f in built.broken if len(f.sources) >= look.settings.least}
    # An address waiting to be asked for again is not known to be fixed.
    waiting = {_key(a) for a in built.waiting}
    for subject, alert in look.going.items():
        if waiting.intersection(alert.members):
            look.unsure.add(subject)
    out = []
    for subject, keys in groups.grouped(look, faults).items():
        if subject_of(subject) in look.unsure:
            continue
        here = [faults[k] for k in keys]
        items = [
            Item(
                What.PAGE,
                built.nodes[source].address,
                [Figure("Answer of the linked address", fault.status)],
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
                what="Pages of the site link to an address that isn't there. "
                + ", ".join(f.address for f in here[:3]),
                figures=[Figure("Broken addresses", len(here)), Figure("Pages to fix", len(items))],
                items=items,
                members=keys,
            )
        )
    return out


def lost(look: Look) -> list[Found]:
    built = linkreport.build(look.workspace.id, look.site)
    # With pages unread, one of them may be the one that links.
    if not built.coverage.read or built.coverage.read < built.coverage.listed:
        raise CannotSay("Not every page's links have been read.")
    had = set(
        Page.objects.in_workspace(look.workspace)
        .filter(id__in=list(built.nodes), linked_on__isnull=False)
        .values_list("id", flat=True)
    )
    pages = {
        str(n.id): n
        for n in built.nodes.values()
        if n.id in had and n.live and not n.in_text and n.id != built.home
    }
    if len(pages) < look.settings.least and not look.going:
        return []
    out = []
    for subject, keys in groups.grouped(look, pages).items():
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


def remember(workspace_id, built: linkreport.Built, day: date) -> None:
    """Note which pages have a link now, so that losing them can be told from never having had any."""
    linked = [n.id for n in built.nodes.values() if n.in_text]
    Page.objects.in_workspace(workspace_id).filter(id__in=linked).update(linked_on=day)
