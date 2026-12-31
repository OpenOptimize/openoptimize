"""Addresses crawlers asked for that the site never had, as far as anything here shows, and the page
each was most likely meant to be. See docs/decisions/0190.

The closest page is found by a fixed rule about the words in an address. It has nothing to do with
how a draft is scored.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from urllib.parse import unquote
from uuid import UUID

from django.db.models import QuerySet

from sites.models import PageUrl

from .figures import _own_pages
from .models import CrawlerLog, CrawlerPageDay

NOT_THERE = (404, 410)
# How much of the two last parts has to be the same words, from 0 to 1.
CLOSE = 0.5
# Words that say nothing of what a page is about.
SMALL = frozenset(
    ("a", "an", "and", "are", "as", "at", "by", "for", "from", "how", "in", "is", "it")
    + ("of", "on", "or", "that", "the", "this", "to", "what", "with", "your")
)
ENDINGS = re.compile(r"\.(html?|php|aspx?|jsp)$")
YEAR = re.compile(r"(19|20)\d\d")


def never_there(log: CrawlerLog, rows: QuerySet) -> QuerySet:
    """Of these totals by address, those for one that was only ever not there: no crawler was given
    it or sent on from it, at any time and whoever it was, and no page of the site is known by it."""
    there = CrawlerPageDay.objects.in_workspace(log.workspace_id).filter(log=log, status__lt=400)
    known = PageUrl.objects.in_workspace(log.workspace_id).filter(page__in=_own_pages(log).values("id"))
    return (
        rows.filter(status__in=NOT_THERE)
        .exclude(address_id__in=there.values("address_id"))
        .exclude(spelled__in=known.values("key"))
    )


def words(part: str) -> frozenset[str]:
    """The words of part of an address, alike whether they are one or many. Years are left out, as
    the same page is often given a new one."""
    said = re.findall(r"[^\W_]+", ENDINGS.sub("", unquote(part).casefold()))
    kept = (w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in said)
    return frozenset(w for w in kept if w not in SMALL and w != "index" and not YEAR.fullmatch(w))


def _parts(address: str) -> tuple[str, frozenset[str], frozenset[str]]:
    """The host of an address, the words of its last part, and all its words."""
    host, _slash, path = address.partition("/")
    parts = [part for part in path.split("?", 1)[0].split("/") if words(part)]
    return host, words(parts[-1]) if parts else frozenset(), words("/".join(parts))


@dataclass(frozen=True)
class Page:
    id: UUID
    address: str
    title: str


class Closest:
    """Finds the page of a site whose address is nearest to one that isn't there."""

    def __init__(self, log: CrawlerLog):
        self._pages: list[tuple[Page, str, frozenset[str], frozenset[str]]] = []
        self._with: dict[str, list[int]] = defaultdict(list)
        listed = _own_pages(log).order_by("address", "id").values_list("id", "address", "title", "h1")
        for id_, address, title, h1 in listed:
            host, last, every = _parts(address.split("://", 1)[-1])
            for word in last:
                self._with[word].append(len(self._pages))
            self._pages.append((Page(id_, address, " ".join((title or h1).split())), host, last, every))

    def to(self, address: str) -> Page | None:
        host, last, every = _parts(address)
        numbers = {w for w in last if w.isdigit()}
        shared = Counter(n for word in last for n in self._with.get(word, ()))
        best, found = None, None
        for n, same in shared.items():
            page, its_host, its_last, its_every = self._pages[n]
            close = 2 * same / (len(last) + len(its_last))
            # Part 2 isn't nearly part 3.
            if close < CLOSE or numbers != {w for w in its_last if w.isdigit()}:
                continue
            order = (-close, -len(every & its_every), its_host != host, len(page.address), page.address)
            if best is None or order < best:
                best, found = order, page
        return found
