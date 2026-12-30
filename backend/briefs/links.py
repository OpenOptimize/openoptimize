"""The pages of a brief's site its draft could link to. See docs/decisions/0122.

The scorer ranks them (docs/decisions/0083). This gathers what it reads, keeps the best with the
brief, and makes the list again when anything it came from has changed. That is settled when the
list is asked for, by comparing a digest, so nothing that changes a page has to know of the briefs."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from typing import Any
from uuid import UUID

from django.db import connection, transaction

from accounts.models import Workspace, hold_workspace
from engine import scorer
from googledata import figures, joining, keywords, properties
from googledata.models import Source
from publishing.models import Publication
from sites import addresses, indexing
from sites.models import Page, PageUrl, Site, SitePage

from .models import Brief, LinkTargets

# As many as the editor can check on each edit. Every page is ranked first.
KEPT = 500
# Bumped when what is sent to the scorer changes, so lists made before are made again.
RULES = 1


@dataclass(frozen=True)
class Links:
    # `no_site`, `no_brief` before it is built, `unread` with no page to suggest, or `ready`.
    state: str
    site: Site | None = None
    # How many of the site's pages were read, and how many of those share a term with the brief.
    read: int = 0
    related: int = 0
    # Holds Search Console figures: see `shown`.
    targets: list[dict] = field(default_factory=list)
    # Every address the draft itself is published at.
    own: list[str] = field(default_factory=list)


def of(brief: Brief) -> Links:
    """The brief's links, made again first if they are out of date."""
    workspace = brief.workspace
    site = Site.objects.in_workspace(workspace).filter(id=brief.site_id).first() if brief.site_id else None
    if site is None:
        return Links("no_site")
    if not brief.data:
        return Links("no_brief", site)
    # The digest is read before what it stands for. A page changed in between makes the list newer
    # than its digest says, and it is made once more the next time.
    pages = _Pages(workspace, site)
    if not pages.count:
        return Links("unread", site)
    own = _own(brief)
    made_from = _digest([RULES, _scorer(), brief.data, own, pages.said()])
    held = LinkTargets.objects.in_workspace(workspace).filter(brief=brief).first()
    if held is None or held.made_from != made_from:
        found = scorer.link_targets(brief.data, pages.gathered(), own)
        held = LinkTargets(targets=found[:KEPT], related=len(found))
        _keep(brief, made_from, held)
    return Links("ready", site, pages.count, held.related, held.targets, own)


def _keep(brief: Brief, made_from: str, held: LinkTargets) -> None:
    with transaction.atomic():
        # The order of decision 0038. A brief deleted meanwhile has no list to keep.
        if not hold_workspace(brief.workspace_id):
            return
        briefs = Brief.objects.in_workspace(brief.workspace_id).select_for_update(no_key=True)
        if briefs.filter(id=brief.id).values_list("id", flat=True).first() is None:
            return
        LinkTargets.objects.update_or_create(
            workspace_id=brief.workspace_id,
            brief_id=brief.id,
            defaults={"made_from": made_from, "targets": held.targets, "related": held.related},
        )


def shown(targets: list[dict], figures: bool) -> list[dict]:
    """The targets for whoever is asking. Someone who may not see Search Console figures is still
    offered the words, without the figures and without being told they are a search."""
    if figures:
        return targets

    def plain(phrase: dict) -> dict:
        sources = ["other" if s == "search" else s for s in phrase["sources"]]
        # A search that is also in the title is the title's, so there is nothing to say of it.
        sources = [s for s in sources if s != "other"] or sources
        return {"text": phrase["text"], "source": sources[0], "sources": sources}

    return [{**t, "phrases": [plain(p) for p in t["phrases"]]} for t in targets]


def listed(brief: Brief, address: str) -> bool:
    """Whether the brief's site has a page at this address."""
    pages = SitePage.objects.in_workspace(brief.workspace).filter(site_id=brief.site_id)
    return pages.filter(page__workspace=brief.workspace, page__address=address).exists()


@cache
def _scorer() -> dict[str, Any]:
    """Its versions, which can't change while the server runs. Asking starts Node."""
    return scorer.version()


def _digest(parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _own(brief: Brief) -> list[str]:
    """Every address the draft's own page has, on whichever site it went to."""
    sent = Publication.objects.in_workspace(brief.workspace).filter(brief=brief)
    rows = list(sent.values_list("page_id", "post_link"))
    ids = {brief.page_id, *(page for page, _ in rows)} - {None}
    found = {link for _, link in rows if link}
    found.update(
        Page.objects.in_workspace(brief.workspace).filter(id__in=ids).values_list("address", flat=True)
    )
    found.update(
        PageUrl.objects.in_workspace(brief.workspace).filter(page__in=ids).values_list("key", flat=True)
    )
    return sorted(found)


class _Pages:
    """The site's pages that can be suggested: read, and inside its rules as they are now."""

    def __init__(self, workspace: Workspace, site: Site) -> None:
        self.workspace, self.site = workspace, site
        self.rules = joining.rules_of(workspace.id, site)
        listed = SitePage.objects.in_workspace(workspace).filter(site_id=site.id).values("page_id")
        self.listed = listed
        self.rows = (
            Page.objects.in_workspace(workspace)
            .filter(indexing.ELIGIBLE, id__in=listed, profile_version__isnull=False)
            .order_by("id")
        )
        found = self.rows.values_list("id", "address")
        self.ids: set[UUID] = {id_ for id_, address in found if self._wanted(address)}
        self.count = len(self.ids)
        self.last, self.held = self._figures()

    def _wanted(self, address: str) -> bool:
        try:
            key = addresses.page_key(addresses.page_address(address))
        except addresses.Refused:
            return False
        return self.rules.keeps(address, key[1], key[2])

    def _figures(self) -> tuple[date | None, list]:
        """The newest day of Search Console figures, and what tells one import from the next."""
        used = properties.of_site(self.workspace, self.site.id)
        days = figures.listed_days(self.workspace, used, Source.WEB) if used else set()
        last = max(days, default=None)
        return last, [sorted(str(p.id) for p in used), len(days), last]

    def _keywords(self) -> tuple[dict[UUID, str], dict[UUID, str]]:
        of_briefs = keywords.of_briefs(self.workspace, self.listed)
        chosen = keywords.chosen(self.workspace, self.site.id)
        return chosen, {page: keyword for page, (_, keyword) in of_briefs.items()}

    def said(self) -> list:
        """All of it, briefly. The database reads the profiles, as together they can be many megabytes."""
        rows = self.rows.values("id", "address", "title", "profile").query.sql_with_params()
        urls = PageUrl._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT md5(string_agg(concat_ws(' ', id, md5(address || ' ' || title),"
                f" jsonb_hash_extended(profile, 0)), ' ' ORDER BY id)) FROM ({rows[0]}) AS p",
                rows[1],
            )
            pages = cursor.fetchone()
            cursor.execute(
                f"SELECT md5(string_agg(concat_ws(' ', page_id, key), ' ' ORDER BY key)) FROM \"{urls}\""
                " WHERE workspace_id = %s",
                [self.workspace.id],
            )
            known = cursor.fetchone()
        chosen, briefs = self._keywords()
        said = [sorted((str(k), v) for k, v in of.items()) for of in (chosen, briefs)]
        rules = [self.rules.covers, self.rules.leaves, self.rules.include, self.rules.exclude]
        return [self.site.id, self.site.title_suffix, rules, pages, known, said, self.held]

    def gathered(self) -> list[dict]:
        """The pages as the scorer reads them."""
        rows = [
            row
            for row in self.rows.values_list(
                "id", "address", "title", "h1", "profile__anchors", "profile__terms"
            )
            if row[0] in self.ids
        ]
        aliases: dict[UUID, list[str]] = defaultdict(list)
        known = PageUrl.objects.in_workspace(self.workspace).filter(page__in=self.listed)
        for page_id, key in known.order_by("key").values_list("page_id", "key"):
            aliases[page_id].append(key)
        _, briefs = self._keywords()
        asked = [(id_, " ".join((title or h1).split()), address) for id_, address, title, h1, _, _ in rows]
        wanted = keywords.targets(self.workspace, self.site, asked, briefs, self.last)
        out = []
        for (id_, address, _, _, anchors, terms), (_, title, _) in zip(rows, asked, strict=True):
            target = wanted[id_]
            page: dict[str, Any] = {
                "address": address,
                "title": title.removesuffix(self.site.title_suffix) if self.site.title_suffix else title,
                "profile": {"anchors": anchors, "terms": terms},
                "aliases": [key for key in aliases[id_] if key != addresses.page_key(address)[0]],
            }
            if target.keyword:
                page["keyword"] = {"text": target.keyword, "suggested": target.source == "suggested"}
            out.append(page)
        return out
