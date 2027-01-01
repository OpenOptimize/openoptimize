"""How each page changed, from what it said each time it was read. See docs/decisions/0172.

`keep` runs in the transaction that writes a page (`sites.indexing.RECORDERS`), with the page held,
so a page's record is always in step with it."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from uuid import UUID

from django.db.models import Count, Exists, OuterRef, Q, QuerySet
from django.db.models.functions import TruncDate

from accounts.models import Workspace
from briefs import schedules
from engine import pagerecord
from googledata.properties import GOOGLE_ZONE
from sites.models import Page, Site, SitePage

from . import moves
from .marks import Asked, Mark, key_of
from .models import PageVersion

# What is learned only by reading what the page says.
CONTENT = ("title", "description", "headings", "text", "links", "canonical", "robots")
# In the order they are shown.
FIELDS = ("blocked", "status", "redirect", "address", *CONTENT)
NAMES = {
    "blocked": "robots.txt",
    "status": "Status",
    "redirect": "Redirect",
    "address": "Address",
    "title": "Title",
    "description": "Description",
    "headings": "Headings",
    "text": "Text",
    "links": "Links",
    "canonical": "Canonical",
    "robots": "Robots",
}
# How many pages a mark names. More are counted.
NAMED = 3
# The job that reads the pages again (`rereading`).
REREAD = "reread_site"


def of(workspace: Workspace | UUID, page_id: UUID) -> QuerySet[PageVersion]:
    return PageVersion.objects.in_workspace(workspace).filter(page_id=page_id).order_by("-found", "-id")


def unread(page: Page) -> bool:
    """Whether the page has to be read in full: "not modified" says nothing of what was never kept."""
    held = of(page.workspace_id, page.id).filter(text__isnull=False).first()
    return held is None or held.rules != pagerecord.VERSION


def _read(page: Page, out) -> dict | None:
    """What one read learned, or None when it learned nothing about the page."""
    empty = dict.fromkeys((*CONTENT, "words", "status"), None) | {
        "address": page.address,
        "blocked": False,
        "redirect": "",
        "via": "",
        "rules": None,
    }
    if out.unsure:
        return None
    if out.mark == Page.Mark.ROBOTS:
        return empty | {"blocked": True}
    # A paid read says where it ended up, not how it got there.
    if (out.hops or out.via == "firecrawl") and out.final and key_of(out.final) != key_of(page.address):
        # What was read is another page's. A page that moved has its new address by now.
        return empty | {"redirect": out.final[:2000]}
    if out.text is None:
        return empty | {"status": out.status} if out.mark == Page.Mark.NOT_OK else None
    return empty | {
        "status": out.status,
        "via": out.via,
        "rules": pagerecord.VERSION,
        "title": out.title,
        "description": out.extra.description,
        "headings": ([[1, out.h1]] if out.h1 else []) + [[h["level"], h["text"]] for h in out.headings],
        "words": len(out.text.split()),
        "text": out.text,
        "links": out.extra.links,
        "canonical": out.canonical[:2000],
        "robots": out.extra.robots,
    }


def before(versions: Iterable[PageVersion]) -> dict | None:
    """What was last known of a page from these, the newest first: how it answered from the newest,
    and what it said from the newest that was read."""
    last = content = None
    for version in versions:
        last = last or version
        if version.text is not None:
            content = version
            break
    if last is None:
        return None
    known = {name: getattr(last, name) for name in ("blocked", "status", "redirect", "address")}
    known |= {name: getattr(content, name, None) for name in (*CONTENT, "words", "via", "rules")}
    known |= {"seen": last.seen, "content_seen": content.seen if content else None}
    return known


def differs(was: dict | None, now: dict) -> list[str]:
    """What is different. What either side doesn't know is no difference."""
    if was is None:
        return []
    names = [name for name in ("blocked", "redirect", "address") if was[name] != now[name]]
    if was["status"] != now["status"] and None not in (was["status"], now["status"]):
        names.append("status")
    if now["text"] is not None and was["text"] is not None:
        # Read another way, or by other rules, the same page can come out differently.
        alike = (was["via"], was["rules"]) == (now["via"], now["rules"])
        names += [name for name in CONTENT if alike and was[name] != now[name]]
    return [name for name in FIELDS if name in names]


def _known(version: PageVersion) -> dict:
    return {name: getattr(version, name) for name in (*FIELDS, "words", "via", "rules")}


def _since(was: dict | None, changed: list[str]) -> datetime | None:
    """When the page was last known to be as it was. What it said can be older than its last answer:
    a page that was gone for a month could have changed at any time in it."""
    if was is None:
        return None
    return was["content_seen"] if {*changed} & {*CONTENT} else was["seen"]


def keep(site: Site, page: Page, out, now: datetime) -> None:
    held = of(page.workspace_id, page.id)
    last = held.first()
    if out.unchanged:
        if last is not None and last.text is not None:
            held.filter(id=last.id).update(seen=now)
        return
    found = _read(page, out)
    if found is None:
        return
    if last is not None and _known(last) == found:
        held.filter(id=last.id).update(seen=now)
        return
    was = before(held.iterator(chunk_size=5))
    changed = differs(was, found)
    PageVersion.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        site=site,
        found=now,
        seen=now,
        since=_since(was, changed),
        changed=changed,
        words_before=was["words"] if was and "text" in changed else None,
        **found,
    )


# --- what the app shows ---------------------------------------------------------------------


def of_site(workspace: Workspace, site: Site) -> QuerySet[PageVersion]:
    """The changes of the pages the site lists and of those joined to one, which are listed no more, and
    those its own reading found."""
    listed = SitePage.objects.in_workspace(workspace).filter(site=site).values("page_id")
    return (
        PageVersion.objects.in_workspace(workspace)
        .filter(
            Q(page_id__in=listed) | Q(page_id__in=moves.came_to(workspace, listed)) | Q(site=site),
            page__excluded=False,
        )
        .exclude(changed=[])
    )


def earlier(version: PageVersion) -> QuerySet[PageVersion]:
    """The page's versions before this one, the newest first."""
    older = Q(found__lt=version.found) | Q(found=version.found, id__lt=version.id)
    return of(version.workspace_id, version.page_id).filter(older)


def recorded(workspace: Workspace, site: Site) -> int:
    listed = SitePage.objects.in_workspace(workspace).filter(site=site, page__excluded=False)
    kept = PageVersion.objects.in_workspace(workspace).filter(page_id=OuterRef("page_id"))
    return listed.filter(Exists(kept)).count()


def said(names: list[str]) -> str:
    """ "Title, text and links", for a mark."""
    words = [NAMES[name] if n == 0 else NAMES[name].lower() for n, name in enumerate(names)]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _within(rows: QuerySet, asked: Asked) -> QuerySet:
    rows = rows.annotate(day=TruncDate("found", tzinfo=GOOGLE_ZONE))
    if asked.first is not None:
        rows = rows.filter(day__gte=asked.first)
    return rows if asked.last is None else rows.filter(day__lte=asked.last)


def _asked(asked: Asked) -> QuerySet:
    rows = _within(of_site(asked.workspace, asked.site), asked)
    if asked.page is None:
        return rows
    return rows.filter(page_id__in=[asked.page, *moves.leads(asked.workspace, now=[asked.page])])


def count(asked: Asked) -> int:
    rows = _asked(asked)
    return rows.count() if asked.page else rows.order_by().values("day").distinct().count()


def marks(asked: Asked) -> list[Mark]:
    """One mark a day, as a new menu or template changes every page at once. For one page, each of its
    changes. A change is marked on the day it was found: it was made between then and the read before."""
    rows = _asked(asked)
    if asked.page is not None:
        return [
            Mark(
                kind="page",
                id=str(version.id),
                start=version.day,
                end=version.day,
                title=f"{said(version.changed)} changed",
                pages=_named([version.address]),
                at=version.found,
            )
            for version in rows.defer("text", "links", "headings").order_by("-day", "-found", "-id")[
                : asked.newest
            ]
        ]
    counts = rows.order_by().values("day").annotate(pages=Count("page_id", distinct=True))
    pages = dict(counts.order_by("-day").values_list("day", "pages")[: asked.newest])
    few = [day for day, count in pages.items() if count <= NAMED]
    named: dict[date, set[str]] = defaultdict(set)
    for day, address in rows.filter(day__in=few).order_by().values_list("day", "page__address").distinct():
        named[day].add(address)
    return [
        Mark(
            kind="page",
            id=day.isoformat(),
            start=day,
            end=day,
            title=f"{count:,} page{'' if count == 1 else 's'} changed",
            pages=_named(sorted(named[day])) if day in named else None,
            many=day not in named,
        )
        for day, count in pages.items()
    ]


def _named(addresses: Iterable[str]) -> dict[str, str]:
    return {key_of(address) or address: address for address in addresses}


def remove_for_site(workspace: Workspace, site_id: UUID) -> None:
    """The pages stay when a site is deleted, and so does what they said. Nothing reads them again."""
    rows = PageVersion.objects.in_workspace(workspace).filter(site_id=site_id)
    held = list(rows.select_for_update(no_key=True).order_by("id").values_list("id", flat=True))
    PageVersion.objects.in_workspace(workspace).filter(id__in=held).update(site=None)
    schedules.drop(workspace.id, REREAD, site_id)
