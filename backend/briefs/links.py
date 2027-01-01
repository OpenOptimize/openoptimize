"""The pages of a brief's site its draft could link to. See docs/decisions/0122.

The scorer ranks them (docs/decisions/0083). This gathers what it reads, keeps the best with the
brief, and makes the list again when anything it came from has changed. That is settled when the
list is asked for, by comparing a digest, so nothing that changes a page has to know of the briefs."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from functools import cache
from typing import Any
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db import connection, transaction
from django.db.models import (
    BooleanField,
    Case,
    F,
    Func,
    IntegerField,
    Max,
    Q,
    QuerySet,
    UUIDField,
    Value,
    When,
)
from django.db.models.functions import Length

from accounts.models import Workspace, hold_workspace
from engine import scorer
from googledata import figures, joining, keywords, properties
from googledata.models import SearchDay, Source
from publishing.models import Publication
from sites import addresses, indexing
from sites.models import Page, PageUrl, Site, SitePage

from .models import Brief, LinkTargets

# As many as the editor can check on each edit. Every page is ranked first.
KEPT = 500
# As many as a search for a page gives.
FOUND = 20
# As many as are looked up for words selected in the draft. The scorer then puts them in order.
CLOSE = 60
# Bumped when what is sent to the scorer or comes back from it changes, so lists made before are made again.
RULES = 2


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


def find(brief: Brief, asked: str, any_word: bool = False) -> tuple[list[dict], bool]:
    """The site's pages with every one of these words in their title, main heading or address, and
    whether there are more. With `any_word`, those with any of them in their title or main heading,
    most first. It reaches every page read. This only looks pages up: which of them is closest to
    some words is the scorer's to say, and so is which words are worth looking for, in which forms."""
    # Not `casefold`, which spells "ß" as "ss" where the database does not.
    words = list(dict.fromkeys(asked.replace("\0", " ").lower().split()))
    words = [word for word in words if not any_word or word.strip("|")][:12]
    site = Site.objects.in_workspace(brief.workspace).filter(id=brief.site_id).first()
    if site is None or not words:
        return [], False
    rows = _readable(brief.workspace, _listed(brief.workspace, site))
    if any_word:
        patterns = [_patterns(word) for word in words]
        rows = rows.annotate(
            # Whole words of the title first: "car" is also how "care" starts.
            whole=_count(_named(whole) for whole, _ in patterns),
            having=_count(Q(title__iregex=start) | Q(h1__iregex=start) for _, start in patterns),
        ).filter(having__gt=0)
    else:
        for word in words:
            has = Q(title__icontains=word) | Q(h1__icontains=word) | Q(address__icontains=word)
            rows = rows.filter(has)
    own = _own(brief)
    # Where a post went is a whole address, and the index holds keys.
    keys = {*own, *(_key(a) for a in own)} - {""}
    itself = PageUrl.objects.in_workspace(brief.workspace).filter(key__in=keys).values("page_id")
    phrase = " ".join(words)
    # A title that starts with what was typed, then one that has it, then the rest.
    nearest = Case(
        When(title__istartswith=phrase, then=0),
        When(title__icontains=phrase, then=1),
        default=2,
        output_field=IntegerField(),
    )
    first = ["-whole", "-having"] if any_word else [nearest]
    rows = rows.exclude(id__in=itself).order_by(*first, Length("title"), "address")
    rules = joining.rules_of(brief.workspace_id, site)
    limit = CLOSE if any_word else FOUND
    out: list[dict] = []
    more = False
    for address, title, h1 in rows.values_list("address", "title", "h1").iterator(chunk_size=200):
        if not _kept_by(rules, address):
            continue
        if len(out) == limit:
            more = True
            break
        out.append({"address": address, "title": _titled(site, title, h1)})
    if own and out:
        # The draft's own page again, by the scorer's keys: a post's address can differ by a closing slash.
        others = set(_others([p["address"] for p in out], own))
        out = [p for p in out if p["address"] in others]
    return out, more


# Letters a title may write with an accent where the words asked for have none.
ACCENTS = {"a": "àáâãäå", "c": "ç", "e": "èéêë", "i": "ìíîï", "n": "ñ", "o": "òóôõöø", "u": "ùúûü"}


# Scripts that run words together, where a word can start and end anywhere.
RUN_TOGETHER = re.compile("[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff]")


def _patterns(word: str) -> tuple[str, str]:
    """For a word in any of its forms, joined by "|": a title that has it whole, and one with a word
    that starts like it."""
    forms = "|".join(
        "".join(f"[{c}{ACCENTS[c]}]" if c in ACCENTS else re.escape(c) for c in form)
        for form in word.split("|")
        if form
    )
    # Nothing can start or end at a sign.
    start = r"\m" if word[0].isalnum() and not RUN_TOGETHER.search(word) else ""
    end = r"\M" if start and word[-1].isalnum() else ""
    return f"{start}({forms}){end}", f"{start}({forms})"


def _named(pattern: str) -> Q:
    """The page's name has it. A page with no title goes by its main heading."""
    return Q(title__iregex=pattern) | Q(title="", h1__iregex=pattern)


def _count(having: Iterable[Q]) -> Any:
    cases = (Case(When(q, then=1), default=0, output_field=IntegerField()) for q in having)
    return sum(cases, Value(0))


def _titled(site: Site, title: str, h1: str) -> str:
    said = " ".join((title or h1).split())
    return said.removesuffix(site.title_suffix) if site.title_suffix else said


def pages_of(workspace: Workspace, site: Site) -> list[dict]:
    """The site's pages that can be suggested, as the scorer reads them."""
    return _Pages(workspace, site).gathered()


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
    offered the words, without the figures: a search is marked `other`, and searches come longest
    first and then A to Z, so their order says nothing of clicks."""
    if figures:
        return targets

    def plain(phrase: dict) -> dict:
        sources = ["other" if s == "search" else s for s in phrase["sources"]]
        return {"text": phrase["text"], "source": sources[0], "sources": sources}

    def plainly(phrases: list[dict]) -> list[dict]:
        out = [plain(p) for p in phrases]
        # Searches only trade places with each other, so the rest stay strongest first.
        searches = sorted(
            (p for p in out if p["source"] == "other"),
            key=lambda p: (-len(re.findall(r"\w+", p["text"])), p["text"]),
        )
        left = iter(searches)
        return [next(left) if p["source"] == "other" else p for p in out]

    return [{**t, "phrases": plainly(t["phrases"])} for t in targets]


def skipping(brief: Brief, held: list[str], address: str, skipped: bool) -> list[str] | None:
    """The skipped addresses with this page put in or taken out, or None for a page that can't be
    suggested. A page is known by every address it has had, so one that moved can be brought back."""
    keys = {_key(address)}
    known = PageUrl.objects.in_workspace(brief.workspace)
    page = known.filter(key__in=keys - {""}).values_list("page_id", flat=True).first()
    if page is not None:
        keys.update(known.filter(page_id=page).values_list("key", flat=True))
    kept = [a for a in held if a != address and (_key(a) or a) not in keys]
    if not skipped:
        return _others(kept, [address, *keys]) if kept else kept
    site = Site.objects.in_workspace(brief.workspace).filter(id=brief.site_id).first()
    if site is None or not _kept_by(joining.rules_of(brief.workspace_id, site), address):
        return None
    listed = _listed(brief.workspace, site, page__address=address)
    return [*kept, address] if _readable(brief.workspace, listed).exists() else None


def page_at(workspace: Workspace, address: str) -> UUID | None:
    """The page known by this address, on whichever site."""
    known = PageUrl.objects.in_workspace(workspace).filter(key=_key(address))
    return known.values_list("page_id", flat=True).first()


def _others(held: list[str], page: list[str]) -> list[str]:
    """Those the scorer takes for another page. It passes over more differences than the index does,
    such as a closing slash, and it is the one that leaves a skipped page out."""
    keys = scorer.address_keys([*held, *page])
    known = set(keys[len(held) :]) - {None}
    return [a for a, key in zip(held, keys, strict=False) if key not in known]


def _key(address: str) -> str:
    try:
        return addresses.page_key(addresses.page_address(address))[0]
    except addresses.Refused:
        return ""


def _kept_by(rules: joining.Rules, address: str) -> bool:
    """Whether the site's rules, as they are now, keep a page at this address."""
    try:
        key = addresses.page_key(addresses.page_address(address))
    except addresses.Refused:
        return False
    return rules.keeps(address, key[1], key[2])


def _listed(workspace: Workspace, site: Site, **only: str) -> list[UUID]:
    """The pages the site lists. Fetched, so that the whole list is never joined to the pages: until Postgres
    has measured the tables again after a site is read, it can take both for tiny and compare every page
    with every listing, which took 23 seconds for 10,000 pages."""
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=site.id, **only)
    return list(listed.values_list("page_id", flat=True))


def _readable(workspace: Workspace, listed: list[UUID]) -> QuerySet[Page]:
    """Those of the listed pages that were read and have what the scorer needs."""
    pages = Page.objects.in_workspace(workspace)
    return pages.filter(_among("id", listed), indexing.ELIGIBLE, profile_version__isnull=False)


def _among(column: str, ids: list[UUID]) -> Func:
    """Whether the column is one of the ids. They go as one array, as `__in` sends each by itself, which
    took seconds for 100,000."""
    held = Value(ids, output_field=ArrayField(UUIDField()))
    return Func(
        F(column), held, template="%(expressions)s)", arg_joiner=" = ANY(", output_field=BooleanField()
    )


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
        self.listed = _listed(workspace, site)
        self.rows = _readable(workspace, self.listed).order_by("id")
        found = self.rows.values_list("id", "address")
        self.ids: set[UUID] = {id_ for id_, address in found if _kept_by(self.rules, address)}
        self.count = len(self.ids)
        self.last, self.held = self._figures()

    def _figures(self) -> tuple[date | None, list]:
        """The newest day of Search Console figures, and what tells one import from the next."""
        used = properties.of_site(self.workspace, self.site.id)
        days = figures.listed_days(self.workspace, used, Source.WEB) if used else set()
        last = max(days, default=None)
        # A day already held can be read again, with other searches in it.
        read = SearchDay.objects.in_workspace(self.workspace).filter(property__in=used)
        newest = read.aggregate(at=Max("imported"))["at"]
        return last, [sorted(str(p.id) for p in used), len(days), last, newest]

    def _keywords(self) -> tuple[dict[UUID, str], dict[UUID, str]]:
        written = Brief.objects.in_workspace(self.workspace).filter(_among("page_id", self.listed))
        of_briefs = keywords.of_briefs(self.workspace, set(written.values_list("page_id", flat=True)))
        chosen = keywords.chosen(self.workspace, self.site.id)
        return chosen, {page: keyword for page, (_, keyword) in of_briefs.items()}

    def said(self) -> list:
        """All of it, briefly. The database reads the profiles, as together they can be many megabytes."""
        rows = self.rows.values("id", "address", "title", "h1", "profile").query.sql_with_params()
        urls = PageUrl._meta.db_table
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT md5(string_agg(concat_ws(' ', id, md5(concat_ws(' ', address, title, h1)),"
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
        # The pages the list will hold, as they were found: one let in since is not among them.
        ids = sorted(map(str, self.ids))
        return [self.site.id, self.site.title_suffix, rules, ids, pages, known, said, self.held]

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
        known = PageUrl.objects.in_workspace(self.workspace).filter(_among("page_id", self.listed))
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
